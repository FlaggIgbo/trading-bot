from common.config import load_settings
from services.trading_service import TradingEngine


def test_trading_engine_places_order_on_valid_tick(tmp_path):
    settings = load_settings()
    settings.kill_switch_path = str(tmp_path / "NO_KILL")
    settings.max_open_positions = 2

    engine = TradingEngine(settings)
    engine.process_event({"type": "coinbase_tick", "symbol": "BTC-USD", "price": 95000.0})
    assert engine.spot_prices["BTC-USD"] == 95000.0

    order = engine.process_event({
        "type": "kalshi_tick",
        "ticker": "KXBTC15M-1",
        "yes_ask": 70,
        "no_ask": 30,
    })
    assert order is not None
    assert order["cmd"] == "create_order"
    assert order["params"]["side"] == "yes"
    assert order["params"]["yes_price"] == 70

    # Duplicate ticker should be skipped
    dup = engine.process_event({
        "type": "kalshi_tick",
        "ticker": "KXBTC15M-1",
        "yes_ask": 70,
        "no_ask": 30,
    })
    assert dup is None


def test_trading_engine_respects_kill_switch(tmp_path):
    kill_file = tmp_path / "KILL_SWITCH"
    kill_file.write_text("stop")

    settings = load_settings()
    settings.kill_switch_path = str(kill_file)

    engine = TradingEngine(settings)
    order = engine.process_event({
        "type": "kalshi_tick",
        "ticker": "KXETH15M-1",
        "yes_ask": 75,
        "no_ask": 25,
    })
    assert order is None
