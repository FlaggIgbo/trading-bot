from prometheus_client import Counter, Gauge, Histogram, start_http_server

# Ingestion metrics
WS_MESSAGES_RECEIVED = Counter(
    "ws_messages_received_total",
    "Total WebSocket messages received",
    ["source"],
)
WS_RECONNECTS = Counter(
    "ws_reconnects_total",
    "Total WebSocket reconnect attempts",
    ["source"],
)

# Queue & DLQ metrics
QUEUE_PUBLISHED = Counter(
    "queue_messages_published_total",
    "Messages published to Redis Stream",
    ["event_type"],
)
QUEUE_DLQ_SENT = Counter(
    "queue_dlq_messages_total",
    "Messages sent to Dead Letter Queue",
    ["group"],
)

# Trading metrics
ORDERS_SENT = Counter(
    "trading_orders_sent_total",
    "Orders sent to Kalshi via WebSocket",
    ["side", "mode"],
)
OPEN_POSITIONS_GAUGE = Gauge(
    "trading_open_positions",
    "Current number of open positions",
)

# TimescaleDB metrics
TIMESCALE_ROWS_WRITTEN = Counter(
    "timescale_rows_written_total",
    "Rows written to TimescaleDB",
    ["table"],
)

# Backtest metrics
BACKTEST_RUNS = Counter(
    "backtest_runs_total",
    "Total backtest runs",
    ["status"],
)
BACKTEST_DURATION_SECONDS = Histogram(
    "backtest_duration_seconds",
    "Time spent running backtest and uploading PDF",
)


def start_metrics_server(port: int) -> None:
    """Start Prometheus /metrics HTTP endpoint."""
    start_http_server(port)
