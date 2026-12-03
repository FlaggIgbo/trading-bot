import asyncio
import json
import os
import time
from typing import Any, Dict, Optional, Tuple

import redis
import websockets

from common.config import Settings, load_settings
from common.kalshi_auth import build_kalshi_ws_headers
from common.metrics import OPEN_POSITIONS_GAUGE, ORDERS_SENT, start_metrics_server
from common.stream_queue import StreamQueue

TRADING_GROUP = "trading_group"
CONSUMER_NAME = "trader-1"

ASSET_MAP = {
    "BTC": "BTC-USD",
    "ETH": "ETH-USD",
    "SOL": "SOL-USD",
    "XRP": "XRP-USD",
    "DOGE": "DOGE-USD",
}


def extract_asset(ticker: str) -> Optional[str]:
    """Map a Kalshi ticker like KXBTC15M-... to a Coinbase symbol like BTC-USD."""
    upper = ticker.upper()
    for code, symbol in ASSET_MAP.items():
        if code in upper:
            return symbol
    return None


def can_open_trade(
    ticker: str,
    open_positions: Dict[str, Dict[str, Any]],
    max_open_positions: int,
    kill_switch_path: str,
) -> Tuple[bool, str]:
    """Check basic risk rules before placing an order."""
    if kill_switch_path and os.path.exists(kill_switch_path):
        return False, "kill_switch_file"
    if os.getenv("KILL_SWITCH", "").lower() in ("1", "true", "yes"):
        return False, "kill_switch_env"
    if ticker in open_positions:
        return False, "already_open"
    if len(open_positions) >= max_open_positions:
        return False, "max_positions_reached"
    return True, "ok"


def pick_trade_side(kalshi_tick: Dict[str, Any]) -> Optional[Tuple[str, int]]:
    """Pick 'yes' or 'no' if ask price is in our 55c-92c momentum band."""
    yes_ask = kalshi_tick.get("yes_ask")
    no_ask = kalshi_tick.get("no_ask")

    if isinstance(yes_ask, (int, float)) and 55 <= int(yes_ask) <= 92:
        return "yes", int(yes_ask)
    if isinstance(no_ask, (int, float)) and 55 <= int(no_ask) <= 92:
        return "no", int(no_ask)
    return None


def build_kalshi_ws_order(
    ticker: str,
    side: str,
    price_cents: int,
    count: int = 1,
    request_id: int = 1,
) -> Dict[str, Any]:
    """Build a Kalshi WebSocket create_order payload."""
    price_field = "yes_price" if side == "yes" else "no_price"
    return {
        "id": request_id,
        "cmd": "create_order",
        "params": {
            "ticker": ticker,
            "action": "buy",
            "side": side,
            "type": "limit",
            "count": count,
            price_field: price_cents,
        },
    }


class TradingEngine:
    """Consumes market events and decides when to buy/sell via Kalshi WebSocket."""

    def __init__(self, settings: Settings):
        self.settings = settings
        self.spot_prices: Dict[str, float] = {}
        self.open_positions: Dict[str, Dict[str, Any]] = {}
        self._next_order_id = 1

    def process_event(self, event: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Process one queue event. Returns an order payload if a trade is triggered."""
        event_type = event.get("type")

        if event_type == "coinbase_tick":
            symbol = event.get("symbol")
            price = event.get("price")
            if symbol and price is not None:
                self.spot_prices[str(symbol)] = float(price)
            return None

        if event_type != "kalshi_tick":
            return None

        ticker = str(event.get("ticker", ""))
        if not ticker:
            raise ValueError("kalshi_tick missing ticker")

        allowed, _reason = can_open_trade(
            ticker,
            self.open_positions,
            self.settings.max_open_positions,
            self.settings.kill_switch_path,
        )
        if not allowed:
            return None

        choice = pick_trade_side(event)
        if choice is None:
            return None

        side, price_cents = choice
        order = build_kalshi_ws_order(
            ticker=ticker,
            side=side,
            price_cents=price_cents,
            count=1,
            request_id=self._next_order_id,
        )
        self._next_order_id += 1

        self.open_positions[ticker] = {
            "side": side,
            "price_cents": price_cents,
            "spot_price": self.spot_prices.get(extract_asset(ticker) or ""),
        }
        mode = "live" if self.settings.enable_live_orders else "paper"
        ORDERS_SENT.labels(side=side, mode=mode).inc()
        OPEN_POSITIONS_GAUGE.set(len(self.open_positions))
        return order


async def send_order_ws(settings: Settings, order: Dict[str, Any]) -> str:
    """Send an order command to Kalshi over WebSocket and return the response."""
    headers = build_kalshi_ws_headers(
        settings.kalshi_api_key_id,
        settings.kalshi_private_key_path,
        settings.kalshi_ws_url,
    )
    async with websockets.connect(settings.kalshi_ws_url, additional_headers=headers) as ws:
        await ws.send(json.dumps(order))
        return await ws.recv()


async def run_trading_loop(settings: Settings) -> None:
    redis_client = redis.from_url(settings.redis_url, decode_responses=True)
    queue = StreamQueue(
        redis_client=redis_client,
        stream_name=settings.stream_name,
        dlq_name=settings.dlq_name,
        max_retries=settings.max_retries,
    )
    queue.ensure_group(TRADING_GROUP)
    engine = TradingEngine(settings)

    while True:
        batch = queue.read_batch(TRADING_GROUP, CONSUMER_NAME, count=20, block_ms=1000)
        for msg_id, event in batch:
            try:
                order = engine.process_event(event)
                if order is not None:
                    if settings.enable_live_orders:
                        await send_order_ws(settings, order)
                    else:
                        print(f"[trading_service] paper order: {order}")
                queue.ack(TRADING_GROUP, msg_id)
            except Exception as exc:
                queue.handle_failure(TRADING_GROUP, msg_id, event, str(exc))
        await asyncio.sleep(0.05)


def main() -> None:
    settings = load_settings()
    metrics_port = int(os.getenv("METRICS_PORT_TRADER", "8002"))
    start_metrics_server(metrics_port)
    print(f"[trading_service] metrics on :{metrics_port}, live={settings.enable_live_orders}")
    asyncio.run(run_trading_loop(settings))


if __name__ == "__main__":
    main()
