import sys
import types
import pytest


def _install_stub_if_missing(module_name: str, builder):
    if module_name not in sys.modules:
        try:
            __import__(module_name)
        except ImportError:
            sys.modules[module_name] = builder()


class _DummyMetric:
    def __init__(self, *args, **kwargs):
        self.count = 0

    def labels(self, **kwargs):
        return self

    def inc(self, amount=1):
        self.count += amount

    def set(self, value):
        self.count = value

    def observe(self, value):
        self.count = value


def _build_prometheus_stub():
    mod = types.ModuleType("prometheus_client")
    mod.Counter = _DummyMetric
    mod.Gauge = _DummyMetric
    mod.Histogram = _DummyMetric
    mod.start_http_server = lambda port: None
    return mod


def _build_simple_stub(name: str):
    return types.ModuleType(name)


def _build_fpdf_stub():
    mod = types.ModuleType("fpdf")

    class FakeFPDF:
        def add_page(self):
            pass

        def set_font(self, *args, **kwargs):
            pass

        def cell(self, *args, **kwargs):
            pass

        def ln(self, *args, **kwargs):
            pass

        def output(self, path):
            with open(path, "wb") as f:
                f.write(b"%PDF-1.4\n%fake\n")

    mod.FPDF = FakeFPDF
    return mod


_install_stub_if_missing("prometheus_client", _build_prometheus_stub)
_install_stub_if_missing("redis", lambda: _build_simple_stub("redis"))
_install_stub_if_missing("psycopg2", lambda: _build_simple_stub("psycopg2"))
_install_stub_if_missing("boto3", lambda: _build_simple_stub("boto3"))
_install_stub_if_missing("fpdf", _build_fpdf_stub)


@pytest.fixture(autouse=True)
def safe_test_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep tests in demo/paper mode."""
    monkeypatch.setenv("KALSHI_WS_URL", "wss://demo-api.kalshi.co/trade-api/ws/v2")
    monkeypatch.setenv("ENABLE_LIVE_ORDERS", "false")
