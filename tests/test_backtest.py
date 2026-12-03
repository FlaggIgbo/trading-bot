from common.config import load_settings
from services.backtest_service import generate_pdf_report, simulate_backtest, upload_pdf_to_storage


class FakeS3Client:
    def __init__(self):
        self.uploads = []

    def upload_file(self, local_path, bucket, key, ExtraArgs=None):
        self.uploads.append((local_path, bucket, key, ExtraArgs))


def test_simulate_backtest_and_pdf(tmp_path):
    ticks = [
        {"ticker": "KXBTC15M-1", "yes_ask": 65, "no_ask": 35, "last_price": 65},
        {"ticker": "KXBTC15M-1", "yes_ask": 80, "no_ask": 20, "last_price": 80},
        {"ticker": "KXETH15M-1", "yes_ask": 40, "no_ask": 60, "last_price": 70},
    ]
    summary = simulate_backtest(ticks)
    assert summary["total_trades"] == 2
    assert summary["wins"] == 1
    assert summary["losses"] == 1
    assert summary["net_pnl_cents"] == (100 - 65) - 60

    pdf_path = str(tmp_path / "report.pdf")
    generate_pdf_report(summary, pdf_path)

    fake_s3 = FakeS3Client()
    settings = load_settings()
    uri = upload_pdf_to_storage(settings, pdf_path, "reports/test.pdf", s3_client=fake_s3)
    assert uri == f"s3://{settings.s3_bucket_name}/reports/test.pdf"
    assert len(fake_s3.uploads) == 1
