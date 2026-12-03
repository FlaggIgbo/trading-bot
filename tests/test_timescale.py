import pytest
from services.timescale_service import ensure_schema, insert_event


class FakeCursor:
    def __init__(self, executed):
        self.executed = executed

    def execute(self, sql, params=None):
        self.executed.append((sql.strip(), params))

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass


class FakeConn:
    def __init__(self):
        self.executed = []
        self.commits = 0

    def cursor(self):
        return FakeCursor(self.executed)

    def commit(self):
        self.commits += 1


def test_ensure_schema_and_inserts():
    conn = FakeConn()
    ensure_schema(conn)
    assert conn.commits == 1
    assert "create_hypertable" in conn.executed[0][0]

    table1 = insert_event(conn, {
        "type": "coinbase_tick",
        "ts": "2026-12-02T12:00:00Z",
        "symbol": "BTC-USD",
        "price": 95000.0,
    })
    assert table1 == "coinbase_ticks"

    table2 = insert_event(conn, {
        "type": "kalshi_tick",
        "ts": "2026-12-02T12:00:01Z",
        "ticker": "KXBTC15M-1",
        "yes_bid": 60,
        "yes_ask": 62,
        "no_bid": 38,
        "no_ask": 40,
        "last_price": 61,
    })
    assert table2 == "kalshi_ticks"
    assert conn.commits == 3


def test_insert_unsupported_event_raises():
    conn = FakeConn()
    with pytest.raises(ValueError):
        insert_event(conn, {"type": "unknown"})
