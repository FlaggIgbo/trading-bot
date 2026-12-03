import asyncio
from datetime import datetime, timezone
import json
import os
from typing import Any, Dict, Optional

import redis
import websockets

from common.config import Settings, load_settings
from common.kalshi_auth import build_kalshi_ws_headers
from common.metrics import WS_MESSAGES_RECEIVED, WS_RECONNECTS, start_metrics_server
from common.stream_queue import StreamQueue


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def parse_coinbase_message(raw_msg: str) -> Optional[Dict[str, Any]]:
    """Convert a Coinbase WebSocket ticker message into a flat event dict."""
    try:
        data = json.loads(raw_msg)
    except json.JSONDecodeError:
        return None

    if data.get("type") != "ticker":
        return None

    price_raw = data.get("price")
    product_id = data.get("product_id")
    if price_raw is None or not product_id:
        return None

    return {
        "type": "coinbase_tick",
        "symbol": str(product_id),
        "price": float(price_raw),
        "ts": str(data.get("time") or now_iso()),
    }


def parse_kalshi_message(raw_msg: str) -> Optional[Dict[str, Any]]:
    """Convert a Kalshi WebSocket ticker message into a flat event dict."""
    try:
        data = json.loads(raw_msg)
    except json.JSONDecodeError:
        return None

    msg_type = data.get("type")
    if msg_type not in ("ticker", "orderbook_delta"):
        return None

    msg = data.get("msg")
    if not isinstance(msg, dict) or not msg.get("market_ticker"):
        return None

    return {
        "type": "kalshi_tick",
        "ticker": str(msg["market_ticker"]),
        "yes_bid": msg.get("yes_bid"),
        "yes_ask": msg.get("yes_ask"),
        "no_bid": msg.get("no_bid"),
        "no_ask": msg.get("no_ask"),
        "last_price": msg.get("price"),
        "ts": now_iso(),
    }


async def ingest_coinbase(queue: StreamQueue, settings: Settings) -> None:
    """Connect to Coinbase WebSocket and publish ticks to Redis Streams."""
    subscribe_msg = json.dumps({
        "type": "subscribe",
        "product_ids": settings.coinbase_products,
        "channels": ["ticker"],
    })

    while True:
        try:
            async with websockets.connect(settings.coinbase_ws_url) as ws:
                await ws.send(subscribe_msg)
                async for raw in ws:
                    WS_MESSAGES_RECEIVED.labels(source="coinbase").inc()
                    event = parse_coinbase_message(raw)
                    if event:
                        queue.publish(event)
        except Exception as exc:
            print(f"[ws_ingest] coinbase error: {exc}")
            WS_RECONNECTS.labels(source="coinbase").inc()
            await asyncio.sleep(3)


async def ingest_kalshi(queue: StreamQueue, settings: Settings) -> None:
    """Connect to Kalshi WebSocket and publish market updates to Redis Streams."""
    subscribe_msg = json.dumps({
        "id": 1,
        "cmd": "subscribe",
        "params": {"channels": ["ticker"]},
    })

    while True:
        try:
            headers = build_kalshi_ws_headers(
                settings.kalshi_api_key_id,
                settings.kalshi_private_key_path,
                settings.kalshi_ws_url,
            )
            async with websockets.connect(settings.kalshi_ws_url, additional_headers=headers) as ws:
                await ws.send(subscribe_msg)
                async for raw in ws:
                    WS_MESSAGES_RECEIVED.labels(source="kalshi").inc()
                    event = parse_kalshi_message(raw)
                    if event:
                        queue.publish(event)
        except Exception as exc:
            print(f"[ws_ingest] kalshi error: {exc}")
            WS_RECONNECTS.labels(source="kalshi").inc()
            await asyncio.sleep(3)


async def run_ingest(settings: Settings) -> None:
    redis_client = redis.from_url(settings.redis_url, decode_responses=True)
    queue = StreamQueue(
        redis_client=redis_client,
        stream_name=settings.stream_name,
        dlq_name=settings.dlq_name,
        max_retries=settings.max_retries,
    )
    await asyncio.gather(
        ingest_coinbase(queue, settings),
        ingest_kalshi(queue, settings),
    )


def main() -> None:
    settings = load_settings()
    metrics_port = int(os.getenv("METRICS_PORT_INGEST", "8001"))
    start_metrics_server(metrics_port)
    print(f"[ws_ingest] metrics on :{metrics_port}, publishing to {settings.stream_name}")
    asyncio.run(run_ingest(settings))


if __name__ == "__main__":
    main()
