from common.config import load_settings
from services.backtest_service import generate_pdf_report, simulate_backtest
from services.trading_service import TradingEngine


def test_smoke_pipeline(tmp_path):
    settings = load_settings()
    settings.kill_switch_path = str(tmp_path / "NO_KILL")

    engine = TradingEngine(settings)
    engine.process_event({"type": "coinbase_tick", "symbol": "BTC-USD", "price": 95000.0})
    order = engine.process_event({
        "type": "kalshi_tick",
        "ticker": "KXBTC15M-SMOKE",
        "yes_ask": 70,
        "no_ask": 30,
        "last_price": 70,
    })
    assert order is not None

    summary = simulate_backtest([
        {"ticker": "KXBTC15M-SMOKE", "yes_ask": 70, "no_ask": 30, "last_price": 80},
    ])
    pdf_path = str(tmp_path / "smoke.pdf")
    generate_pdf_report(summary, pdf_path)
    assert (tmp_path / "smoke.pdf").exists()
