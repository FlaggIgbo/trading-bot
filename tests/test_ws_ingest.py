import json
from services.ws_ingest import parse_coinbase_message, parse_kalshi_message


def test_parse_coinbase_ticker():
    raw = json.dumps({
        "type": "ticker",
        "product_id": "BTC-USD",
        "price": "95123.45",
        "time": "2026-12-02T12:00:00Z",
    })
    event = parse_coinbase_message(raw)
    assert event == {
        "type": "coinbase_tick",
        "symbol": "BTC-USD",
        "price": 95123.45,
        "ts": "2026-12-02T12:00:00Z",
    }


def test_parse_coinbase_ignores_non_ticker():
    assert parse_coinbase_message(json.dumps({"type": "heartbeat"})) is None
    assert parse_coinbase_message("not-json") is None


def test_parse_kalshi_ticker():
    raw = json.dumps({
        "type": "ticker",
        "msg": {
            "market_ticker": "KXBTC15M-26DEC02",
            "yes_bid": 60,
            "yes_ask": 62,
            "no_bid": 38,
            "no_ask": 40,
            "price": 61,
        },
    })
    event = parse_kalshi_message(raw)
    assert event is not None
    assert event["type"] == "kalshi_tick"
    assert event["ticker"] == "KXBTC15M-26DEC02"
    assert event["yes_ask"] == 62
