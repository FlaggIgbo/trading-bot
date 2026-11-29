"""
Step 3: Settler
===============
Checks OPEN positions where close_time < now, queries Kalshi for the market resolution,
computes PnL in cents, and marks the position SETTLED in SQLite.
"""

from datetime import datetime, timezone

from db import MarketResult, MarketStatus, PositionStatus, normalize_market_result
from logging.analytics import analytics


class Settler:
    def __init__(self, client, db):
        # Kalshi REST API client and SQLite database
        self.client = client
        self.db = db

    def compute_pnl_cents(self, side, price_cents, count, result):
        # Binary contract pays 100 cents if our side matches the result, or 0 cents if we lost
        won = str(side).strip().lower() == str(result).strip().lower()
        if won:
            return (100 - int(price_cents)) * int(count)
        else:
            return -int(price_cents) * int(count)

    def is_market_resolved(self, market):
        # In Kalshi API v2, resolved markets have status in ('determined', 'finalized', 'settled')
        # and a populated result ('yes' or 'no')
        if not isinstance(market, dict):
            return False
        status = str(market.get("status", "")).lower()
        result = str(market.get("result", "")).lower()
        resolved_statuses = (
            MarketStatus.DETERMINED.value,
            MarketStatus.FINALIZED.value,
            MarketStatus.SETTLED.value,
        )
        resolved_results = (MarketResult.YES.value, MarketResult.NO.value)
        return status in resolved_statuses and result in resolved_results

    def settle(self, now_iso=None):
        # Default to current UTC time in ISO 8601 format (e.g. '2026-11-01T19:45:00Z')
        if now_iso is None:
            now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

        # 1. Read OPEN positions where close_time < now from SQLite
        open_positions = self.db.get_positions_to_settle(now_iso)
        settled_positions = []

        # If running in live mode, fetch actual settlement records from Kalshi portfolio API
        live_settlements = {}
        if getattr(self.client, "live_orders", False) and hasattr(self.client, "get_settlements"):
            try:
                for s in self.client.get_settlements():
                    t = s.get("ticker")
                    if t:
                        live_settlements[t] = s
            except Exception as e:
                analytics.warning(f"Could not fetch live settlements from Kalshi: {e}")

        for pos in open_positions:
            ticker = pos["ticker"]
            client_order_id = pos["client_order_id"]

            # If resting limit order was filled, let Trader/RiskEngine reconcile it via take-profit
            if getattr(self.client, "live_orders", False) and pos.get("resting_order_id") and hasattr(self.client, "get_order"):
                try:
                    order_info = self.client.get_order(pos["resting_order_id"])
                    if order_info and isinstance(order_info, dict) and order_info.get("status") == "executed":
                        continue
                except Exception:
                    pass

            # Check if Kalshi has settled this market in portfolio
            if ticker in live_settlements:
                s_info = live_settlements[ticker]
                result = normalize_market_result(s_info.get("market_result", ""))
                # If Kalshi provides official portfolio settlement costs & revenue, compute exact PnL
                if "yes_total_cost_dollars" in s_info or "no_total_cost_dollars" in s_info:
                    try:
                        cost = float(s_info.get("yes_total_cost_dollars", 0.0)) + float(s_info.get("no_total_cost_dollars", 0.0)) + float(s_info.get("fee_cost", 0.0))
                        val = float(s_info.get("value", 0.0))
                        raw_rev = float(s_info.get("revenue") or 0.0)
                        effective_payout = (raw_rev / 100.0) if raw_rev > 0 else (val / 100.0)
                        pnl_cents = int(round((effective_payout - cost) * 100))
                    except Exception:
                        pnl_cents = self.compute_pnl_cents(
                            side=pos["side"],
                            price_cents=pos["price_cents"],
                            count=pos["count"],
                            result=result,
                        )
                else:
                    pnl_cents = self.compute_pnl_cents(
                        side=pos["side"],
                        price_cents=pos["price_cents"],
                        count=pos["count"],
                        result=result,
                    )
            else:
                # 2. GET market resolution from Kalshi
                market = self.client.get_market(ticker)
                if not self.is_market_resolved(market):
                    # In demo environment, demo API often delays populating resolution results.
                    # Fallback to querying public production Kalshi API for real resolution.
                    if "demo" in getattr(self.client, "base_url", "").lower():
                        try:
                            import requests
                            prod_url = f"https://api.elections.kalshi.com/trade-api/v2/markets/{ticker}"
                            resp = requests.get(prod_url, timeout=5)
                            if resp.status_code == 200:
                                prod_m = resp.json().get("market", {})
                                if self.is_market_resolved(prod_m):
                                    market = prod_m
                        except Exception:
                            pass
                if not self.is_market_resolved(market):
                    continue

                result = normalize_market_result(market.get("result", ""))
                pnl_cents = self.compute_pnl_cents(
                    side=pos["side"],
                    price_cents=pos["price_cents"],
                    count=pos["count"],
                    result=result,
                )

            # 3. Write SETTLED + PnL to SQLite
            self.db.settle_position(
                client_order_id=client_order_id,
                pnl_cents=pnl_cents,
                result=result,
            )
            analytics.track(
                "settlement",
                message=f"Settled {ticker} ({pos['side']}): result={result.upper()}, PnL={pnl_cents} cents.",
                ticker=ticker,
                side=str(pos["side"]),
                result=result.upper(),
                pnl_cents=pnl_cents,
            )

            settled_positions.append({
                "client_order_id": client_order_id,
                "ticker": ticker,
                "side": pos["side"],
                "result": result.upper(),
                "pnl_cents": pnl_cents,
                "status": PositionStatus.SETTLED,
            })

        # 4. In live mode, reconcile all previously settled positions against Kalshi official records
        if getattr(self.client, "live_orders", False) and live_settlements and hasattr(self.db, "conn"):
            try:
                cursor = self.db.conn.cursor()
                cursor.execute("SELECT client_order_id, ticker, pnl_cents FROM positions WHERE status='SETTLED'")
                for cid, t, db_pnl in cursor.fetchall():
                    if t in live_settlements:
                        s = live_settlements[t]
                        if "yes_total_cost_dollars" in s or "no_total_cost_dollars" in s:
                            c = float(s.get("yes_total_cost_dollars", 0.0)) + float(s.get("no_total_cost_dollars", 0.0)) + float(s.get("fee_cost", 0.0))
                            v = float(s.get("value", 0.0))
                            r = float(s.get("revenue") or 0.0)
                            payout = (r / 100.0) if r > 0 else (v / 100.0)
                            official_pnl = int(round((payout - c) * 100))
                            if db_pnl != official_pnl:
                                cursor.execute("UPDATE positions SET pnl_cents = ? WHERE client_order_id = ?", (official_pnl, cid))
                                self.db.conn.commit()
            except Exception:
                pass

        return settled_positions
