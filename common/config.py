from dataclasses import dataclass
import os
from typing import List
from dotenv import load_dotenv

load_dotenv()


@dataclass
class Settings:
    # WebSockets
    kalshi_ws_url: str
    kalshi_api_key_id: str
    kalshi_private_key_path: str
    coinbase_ws_url: str
    coinbase_products: List[str]

    # Trading
    enable_live_orders: bool
    max_open_positions: int
    kill_switch_path: str

    # Redis Streams + DLQ
    redis_url: str
    stream_name: str
    dlq_name: str
    max_retries: int

    # TimescaleDB
    timescale_dsn: str

    # Storage (R2 or MinIO)
    storage_backend: str
    s3_endpoint_url: str
    s3_access_key: str
    s3_secret_key: str
    s3_bucket_name: str

    # Backtest
    backtest_interval_seconds: int
    backtest_lookback_hours: int


def load_settings() -> Settings:
    """Load all app settings from environment variables."""
    products_raw = os.getenv("COINBASE_PRODUCTS", "BTC-USD,ETH-USD,SOL-USD")
    products = [p.strip() for p in products_raw.split(",") if p.strip()]

    backend = os.getenv("STORAGE_BACKEND", "minio").lower()
    if backend == "r2":
        endpoint = os.getenv("R2_ENDPOINT_URL", "")
        access_key = os.getenv("R2_ACCESS_KEY_ID", "")
        secret_key = os.getenv("R2_SECRET_ACCESS_KEY", "")
        bucket = os.getenv("R2_BUCKET_NAME", "backtest-reports")
    else:
        endpoint = os.getenv("MINIO_ENDPOINT_URL", "http://localhost:9000")
        access_key = os.getenv("MINIO_ACCESS_KEY", "minioadmin")
        secret_key = os.getenv("MINIO_SECRET_KEY", "minioadmin")
        bucket = os.getenv("MINIO_BUCKET_NAME", "backtest-reports")

    return Settings(
        kalshi_ws_url=os.getenv("KALSHI_WS_URL", "wss://demo-api.kalshi.co/trade-api/ws/v2"),
        kalshi_api_key_id=os.getenv("KALSHI_API_KEY_ID", ""),
        kalshi_private_key_path=os.getenv("KALSHI_PRIVATE_KEY_PATH", ""),
        coinbase_ws_url=os.getenv("COINBASE_WS_URL", "wss://ws-feed.exchange.coinbase.com"),
        coinbase_products=products,
        enable_live_orders=os.getenv("ENABLE_LIVE_ORDERS", "false").lower() == "true",
        max_open_positions=int(os.getenv("MAX_OPEN_POSITIONS", "5")),
        kill_switch_path=os.getenv("KILL_SWITCH_PATH", "KILL_SWITCH"),
        redis_url=os.getenv("REDIS_URL", "redis://localhost:6379/0"),
        stream_name=os.getenv("REDIS_STREAM_NAME", "market_events"),
        dlq_name=os.getenv("REDIS_DLQ_NAME", "market_events:dlq"),
        max_retries=int(os.getenv("REDIS_MAX_RETRIES", "3")),
        timescale_dsn=os.getenv(
            "TIMESCALE_DSN",
            "postgresql://postgres:postgres_password@localhost:5433/trading_bot",
        ),
        storage_backend=backend,
        s3_endpoint_url=endpoint,
        s3_access_key=access_key,
        s3_secret_key=secret_key,
        s3_bucket_name=bucket,
        backtest_interval_seconds=int(os.getenv("BACKTEST_INTERVAL_SECONDS", "3600")),
        backtest_lookback_hours=int(os.getenv("BACKTEST_LOOKBACK_HOURS", "24")),
    )
