# Trading Bot

WebSocket-first trading system for Coinbase and Kalshi.

## Architecture

```
Coinbase WS ─┐
             ├─▶ ws_ingest ─▶ Redis Streams (+ DLQ) ─┬─▶ trading_service ──▶ Kalshi WS (orders)
Kalshi WS   ─┘                                       └─▶ timescale_service ──▶ TimescaleDB
                                                                                   │
Cron / Scheduler ──▶ backtest_service ─────────────────────────────────────────────┘
                           │
                           ▼
                    PDF Report ──▶ Cloudflare R2 / MinIO
```

- **Telemetry**: All services expose Prometheus metrics via `prometheus-client` (`8001`–`8004`), scraped by Prometheus on `:9090`.
- **Architecture Decisions**: See [`docs/adr/README.md`](./docs/adr/README.md).

## Quick Start

1. Start Redis, TimescaleDB (`localhost:5433`), MinIO (`localhost:9000` / console `9001`), and Prometheus (`localhost:9090`):
   ```bash
   docker compose up -d
   ```

2. Copy `.env.example` to `.env` and fill in your credentials:
   ```bash
   cp .env.example .env
   ```

3. Install Python dependencies:
   ```bash
   pip install -r requirements.txt
   ```

4. Run each service:
   ```bash
   python -m services.ws_ingest
   python -m services.trading_service
   python -m services.timescale_service
   python -m services.backtest_service --once   # or omit --once to run on a schedule
   ```

5. Run tests:
   ```bash
   pytest -q
   ```
