import os
import time
from typing import Any, Dict

import psycopg2
import redis

from common.config import Settings, load_settings
from common.metrics import TIMESCALE_ROWS_WRITTEN, start_metrics_server
from common.stream_queue import StreamQueue

TIMESCALE_GROUP = "timescale_group"
CONSUMER_NAME = "timescale-1"

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS coinbase_ticks (
    ts TIMESTAMPTZ NOT NULL,
    symbol TEXT NOT NULL,
    price DOUBLE PRECISION NOT NULL
);
SELECT create_hypertable('coinbase_ticks', 'ts', if_not_exists => TRUE);

CREATE TABLE IF NOT EXISTS kalshi_ticks (
    ts TIMESTAMPTZ NOT NULL,
    ticker TEXT NOT NULL,
    yes_bid INTEGER,
    yes_ask INTEGER,
    no_bid INTEGER,
    no_ask INTEGER,
    last_price INTEGER
);
SELECT create_hypertable('kalshi_ticks', 'ts', if_not_exists => TRUE);
"""


def ensure_schema(conn: Any) -> None:
    """Create TimescaleDB tables and hypertables if they do not exist."""
    with conn.cursor() as cur:
        cur.execute(SCHEMA_SQL)
    conn.commit()


def insert_event(conn: Any, event: Dict[str, Any]) -> str:
    """Insert one queue event into TimescaleDB. Returns the table name."""
    event_type = event.get("type")

    if event_type == "coinbase_tick":
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO coinbase_ticks (ts, symbol, price) VALUES (%s, %s, %s)",
                (event["ts"], event["symbol"], float(event["price"])),
            )
        conn.commit()
        TIMESCALE_ROWS_WRITTEN.labels(table="coinbase_ticks").inc()
        return "coinbase_ticks"

    if event_type == "kalshi_tick":
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO kalshi_ticks (ts, ticker, yes_bid, yes_ask, no_bid, no_ask, last_price)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    event["ts"],
                    event["ticker"],
                    event.get("yes_bid"),
                    event.get("yes_ask"),
                    event.get("no_bid"),
                    event.get("no_ask"),
                    event.get("last_price"),
                ),
            )
        conn.commit()
        TIMESCALE_ROWS_WRITTEN.labels(table="kalshi_ticks").inc()
        return "kalshi_ticks"

    raise ValueError(f"Unsupported event type: {event_type}")


def run_timescale_loop(settings: Settings) -> None:
    redis_client = redis.from_url(settings.redis_url, decode_responses=True)
    queue = StreamQueue(
        redis_client=redis_client,
        stream_name=settings.stream_name,
        dlq_name=settings.dlq_name,
        max_retries=settings.max_retries,
    )
    queue.ensure_group(TIMESCALE_GROUP)

    conn = psycopg2.connect(settings.timescale_dsn)
    ensure_schema(conn)

    while True:
        batch = queue.read_batch(TIMESCALE_GROUP, CONSUMER_NAME, count=50, block_ms=1000)
        for msg_id, event in batch:
            try:
                insert_event(conn, event)
                queue.ack(TIMESCALE_GROUP, msg_id)
            except Exception as exc:
                conn.rollback()
                queue.handle_failure(TIMESCALE_GROUP, msg_id, event, str(exc))
        time.sleep(0.05)


def main() -> None:
    settings = load_settings()
    metrics_port = int(os.getenv("METRICS_PORT_TIMESCALE", "8003"))
    start_metrics_server(metrics_port)
    print(f"[timescale_service] metrics on :{metrics_port}")
    run_timescale_loop(settings)


if __name__ == "__main__":
    main()
