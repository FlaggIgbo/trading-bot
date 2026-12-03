import argparse
from datetime import datetime, timezone
import os
import time
from typing import Any, Dict, List

import boto3
from fpdf import FPDF
import psycopg2

from common.config import Settings, load_settings
from common.metrics import BACKTEST_DURATION_SECONDS, BACKTEST_RUNS, start_metrics_server
from services.trading_service import pick_trade_side


def fetch_kalshi_history(conn: Any, lookback_hours: int = 24) -> List[Dict[str, Any]]:
    """Fetch recent Kalshi ticks from TimescaleDB."""
    query = """
        SELECT ts, ticker, yes_bid, yes_ask, no_bid, no_ask, last_price
        FROM kalshi_ticks
        WHERE ts >= NOW() - (%s || ' hours')::INTERVAL
        ORDER BY ts ASC
    """
    with conn.cursor() as cur:
        cur.execute(query, (str(lookback_hours),))
        rows = cur.fetchall()

    ticks: List[Dict[str, Any]] = []
    for row in rows:
        ticks.append({
            "ts": str(row[0]),
            "ticker": str(row[1]),
            "yes_bid": row[2],
            "yes_ask": row[3],
            "no_bid": row[4],
            "no_ask": row[5],
            "last_price": row[6],
        })
    return ticks


def simulate_backtest(ticks: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Replay ticks per ticker and compute win rate and net PnL in cents."""
    entries: Dict[str, Dict[str, Any]] = {}
    latest_yes: Dict[str, int] = {}

    for tick in ticks:
        ticker = tick.get("ticker", "")
        if not ticker:
            continue

        if tick.get("last_price") is not None:
            latest_yes[ticker] = int(tick["last_price"])

        if ticker in entries:
            continue

        choice = pick_trade_side(tick)
        if choice is not None:
            side, price_cents = choice
            entries[ticker] = {
                "ticker": ticker,
                "side": side,
                "entry_cents": price_cents,
            }

    trades: List[Dict[str, Any]] = []
    wins = 0
    losses = 0
    net_pnl_cents = 0

    for ticker, entry in entries.items():
        final_yes = latest_yes.get(ticker, entry["entry_cents"])
        won = final_yes >= 50 if entry["side"] == "yes" else final_yes < 50
        pnl = (100 - entry["entry_cents"]) if won else -entry["entry_cents"]

        if won:
            wins += 1
        else:
            losses += 1
        net_pnl_cents += pnl

        trades.append({
            "ticker": ticker,
            "side": entry["side"],
            "entry_cents": entry["entry_cents"],
            "won": won,
            "pnl_cents": pnl,
        })

    total = len(trades)
    win_rate = round((wins / total) * 100, 2) if total > 0 else 0.0
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "total_trades": total,
        "wins": wins,
        "losses": losses,
        "win_rate": win_rate,
        "net_pnl_cents": net_pnl_cents,
        "trades": trades,
    }


def generate_pdf_report(summary: Dict[str, Any], output_path: str) -> str:
    """Create a simple PDF backtest report."""
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 16)
    pdf.cell(0, 10, "Trading Bot Backtest Report", ln=True)

    pdf.set_font("Helvetica", "", 11)
    pdf.cell(0, 8, f"Generated: {summary['generated_at']}", ln=True)
    pdf.cell(0, 8, f"Total Trades: {summary['total_trades']}", ln=True)
    pdf.cell(0, 8, f"Wins / Losses: {summary['wins']} / {summary['losses']}", ln=True)
    pdf.cell(0, 8, f"Win Rate: {summary['win_rate']}%", ln=True)
    pdf.cell(0, 8, f"Net PnL: {summary['net_pnl_cents']} cents", ln=True)
    pdf.ln(6)

    pdf.set_font("Helvetica", "B", 12)
    pdf.cell(0, 8, "Trades", ln=True)
    pdf.set_font("Helvetica", "", 10)
    for t in summary["trades"][:50]:
        line = (
            f"{t['ticker']} | side={t['side']} | entry={t['entry_cents']}c "
            f"| won={t['won']} | pnl={t['pnl_cents']}c"
        )
        pdf.cell(0, 7, line, ln=True)

    pdf.output(output_path)
    return output_path


def upload_pdf_to_storage(
    settings: Settings,
    local_path: str,
    object_key: str,
    s3_client: Any = None,
) -> str:
    """Upload PDF report to Cloudflare R2 or MinIO."""
    client = s3_client or boto3.client(
        "s3",
        endpoint_url=settings.s3_endpoint_url,
        aws_access_key_id=settings.s3_access_key,
        aws_secret_access_key=settings.s3_secret_key,
    )
    client.upload_file(
        local_path,
        settings.s3_bucket_name,
        object_key,
        ExtraArgs={"ContentType": "application/pdf"},
    )
    return f"s3://{settings.s3_bucket_name}/{object_key}"


def run_once(settings: Settings) -> str:
    """Run one backtest cycle: query TimescaleDB, build PDF, upload to R2/MinIO."""
    start = time.time()
    try:
        conn = psycopg2.connect(settings.timescale_dsn)
        try:
            ticks = fetch_kalshi_history(conn, settings.backtest_lookback_hours)
        finally:
            conn.close()

        summary = simulate_backtest(ticks)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        local_pdf = f"/tmp/backtest_{stamp}.pdf"
        generate_pdf_report(summary, local_pdf)
        uri = upload_pdf_to_storage(settings, local_pdf, f"reports/backtest_{stamp}.pdf")

        BACKTEST_RUNS.labels(status="success").inc()
        return uri
    except Exception:
        BACKTEST_RUNS.labels(status="error").inc()
        raise
    finally:
        BACKTEST_DURATION_SECONDS.observe(time.time() - start)


def main() -> None:
    parser = argparse.ArgumentParser(description="Scheduled Backtest PDF Service")
    parser.add_argument("--once", action="store_true", help="Run one backtest and exit (for cron)")
    args = parser.parse_args()

    settings = load_settings()
    metrics_port = int(os.getenv("METRICS_PORT_BACKTEST", "8004"))
    start_metrics_server(metrics_port)

    if args.once:
        uri = run_once(settings)
        print(f"[backtest_service] uploaded {uri}")
        return

    print(f"[backtest_service] scheduler every {settings.backtest_interval_seconds}s, metrics :{metrics_port}")
    while True:
        try:
            uri = run_once(settings)
            print(f"[backtest_service] uploaded {uri}")
        except Exception as exc:
            print(f"[backtest_service] run failed: {exc}")
        time.sleep(settings.backtest_interval_seconds)


if __name__ == "__main__":
    main()
