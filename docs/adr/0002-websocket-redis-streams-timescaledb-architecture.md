# 0002. WebSocket Ingestion, Redis Streams + DLQ, TimescaleDB, Prometheus, and Scheduled PDF Backtesting

## Metadata
- **Status**: Accepted
- **Date**: 2026-12-02
- **Deciders**: Engineering Team
- **Consulted**: Trading & Infrastructure Reviewers
- **Informed**: All Team Members

---

## Context & Problem Statement
The original trading bot used a single-process 15-minute REST polling loop, SQLite (`db.py`), ClickHouse logging, and an ad-hoc backtest script. That coupling made real-time market updates slow, required polling REST APIs, and mixed storage, execution, and analytics in one process.

We needed a simpler, event-driven architecture where:
1. Market data from Coinbase and Kalshi is ingested in real time via WebSockets.
2. Events are buffered durably in a queue with a Dead Letter Queue (DLQ) and fanned out to both trading and time-series storage.
3. Order execution communicates with Kalshi via WebSockets.
4. Backtesting runs on a cron/scheduler, reads historical ticks, and outputs PDF reports to Cloudflare R2 / MinIO.
5. Telemetry is exposed via Python `prometheus-client`.
6. Every file remains simple enough for any engineer to read quickly.

## Decision Drivers
- Remove REST polling overhead and legacy systems (REST clients, ClickHouse, SQLite).
- Decouple ingestion from trading execution and database writes using Redis Streams consumer groups.
- Isolate poison/failing messages into a Dead Letter Queue (`market_events:dlq`) after `REDIS_MAX_RETRIES`.
- Standardize observability with `prometheus-client` metrics on ports `8001`–`8004`.
- Keep all service code flat, small, and easy to follow.

## Considered Options
- **Option 1**: Keep single-process REST polling + SQLite + ClickHouse.
- **Option 2**: WebSocket ingestion -> Redis Streams (+ DLQ) -> independent `trading_service` (Kalshi WS orders) & `timescale_service` (TimescaleDB hypertables) + scheduled `backtest_service` (PDF -> R2/MinIO) + Prometheus instrumentation.
- **Option 3**: Full Kafka + Flink cluster.

## Decision Outcome
Chosen Option: **Option 2**, because it gives us real-time WebSocket streaming, durable fan-out via Redis Streams consumer groups, time-series SQL via TimescaleDB, and simple operational overhead via Docker Compose without Kafka's complexity.

## Consequences
### Positive Impacts
- Independent consumer groups (`trading_group`, `timescale_group`) ensure both trading and storage receive every tick without blocking each other.
- Failed messages are retried up to `REDIS_MAX_RETRIES` and then moved to `market_events:dlq` + ACKed so consumers never stall.
- Automated backtests produce portable PDFs stored in S3-compatible R2/MinIO.

### Negative Impacts / Trade-offs
- Requires running Redis, TimescaleDB, MinIO (or R2), and Prometheus alongside the Python services.

### Risk & Safety Safeguards
- `ENABLE_LIVE_ORDERS` defaults to `false` (paper mode).
- Kill switch (`KILL_SWITCH_PATH` file or `KILL_SWITCH` env var) and `MAX_OPEN_POSITIONS` are checked before every order.

## References & Related Artifacts
- [README.md](../../README.md)
- [docker-compose.yml](../../docker-compose.yml)
