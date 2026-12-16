"""Integration tests for POST /api/market-data/import."""

from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.database import get_connection, init_db
from app.main import app
from app.routes.market_data import MAX_UPLOAD_BYTES, get_database_path


class MarketDataImportApiTests(unittest.TestCase):
    """Endpoint tests for CSV market-data upload, validation, and temp cleanup."""

    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.base_path = Path(self.temp_dir.name)
        self.db_path = self.base_path / "market_data_api_test.db"
        self.upload_tmp_dir = self.base_path / "upload_tmp"
        self.upload_tmp_dir.mkdir(parents=True, exist_ok=True)
        init_db(self.db_path)

        app.dependency_overrides[get_database_path] = lambda: self.db_path
        self.client = TestClient(app)

    def tearDown(self) -> None:
        app.dependency_overrides.clear()
        self.temp_dir.cleanup()

    def test_successful_csv_upload_and_counts(self) -> None:
        csv_body = (
            "symbol,recorded_at,open,high,low,close,volume\n"
            "TCS,2026-12-15,4100.0,4150.0,4090.0,4140.0,85000\n"
            "INFY,2026-12-15,1800.0,1820.0,1790.0,1810.0,50000\n"
        ).encode("utf-8")

        resp = self.client.post(
            "/api/market-data/import",
            data={"data_source": "yfinance", "data_type": "historical"},
            files={"file": ("nse_prices.csv", csv_body, "text/csv")},
        )

        self.assertEqual(resp.status_code, 200)
        payload = resp.json()
        self.assertEqual(
            payload,
            {
                "inserted_count": 2,
                "skipped_count": 0,
                "rejected_count": 0,
                "rejected_rows": [],
            },
        )

        conn = get_connection(self.db_path)
        try:
            count = conn.execute("SELECT COUNT(*) FROM stock_data;").fetchone()[0]
            self.assertEqual(count, 2)
        finally:
            conn.close()

    def test_mixed_inserted_skipped_and_rejected_counts(self) -> None:
        initial_csv = (
            "symbol,recorded_at,open,high,low,close,volume\n"
            "TCS,2026-12-15,4100.0,4150.0,4090.0,4140.0,85000\n"
        ).encode("utf-8")
        first = self.client.post(
            "/api/market-data/import",
            data={"data_source": "yfinance", "data_type": "historical"},
            files={"file": ("first.csv", initial_csv, "text/csv")},
        )
        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.json()["inserted_count"], 1)

        mixed_csv = (
            "symbol,recorded_at,open,high,low,close,volume\n"
            "TCS,2026-12-15,4100.0,4150.0,4090.0,4140.0,85000\n"
            "INFY,2026-12-15,1800.0,1820.0,1790.0,1810.0,50000\n"
            "UNKNOWNCO,2026-12-15,100.0,110.0,95.0,105.0,1000\n"
        ).encode("utf-8")
        second = self.client.post(
            "/api/market-data/import",
            data={"data_source": "yfinance", "data_type": "historical"},
            files={"file": ("mixed.csv", mixed_csv, "text/csv")},
        )
        self.assertEqual(second.status_code, 200)
        body = second.json()
        self.assertEqual(body["inserted_count"], 1)
        self.assertEqual(body["skipped_count"], 1)
        self.assertEqual(body["rejected_count"], 1)
        self.assertEqual(len(body["rejected_rows"]), 1)
        self.assertEqual(body["rejected_rows"][0]["row_number"], 4)
        self.assertEqual(body["rejected_rows"][0]["symbol"], "UNKNOWNCO")
        self.assertIn("Unknown company symbol", body["rejected_rows"][0]["reason"])

    def test_invalid_file_extension_or_content(self) -> None:
        resp_ext = self.client.post(
            "/api/market-data/import",
            data={"data_source": "yfinance", "data_type": "historical"},
            files={"file": ("prices.txt", b"a,b\n1,2\n", "text/plain")},
        )
        self.assertEqual(resp_ext.status_code, 400)

        resp_mime = self.client.post(
            "/api/market-data/import",
            data={"data_source": "yfinance", "data_type": "historical"},
            files={"file": ("prices.csv", b"{}", "application/json")},
        )
        self.assertEqual(resp_mime.status_code, 400)

        resp_binary = self.client.post(
            "/api/market-data/import",
            data={"data_source": "yfinance", "data_type": "historical"},
            files={"file": ("prices.csv", b"\x00\x01\x02", "text/csv")},
        )
        self.assertEqual(resp_binary.status_code, 400)

        resp_non_utf8 = self.client.post(
            "/api/market-data/import",
            data={"data_source": "yfinance", "data_type": "historical"},
            files={"file": ("prices.csv", b"\xff\xfe\xfd", "text/csv")},
        )
        self.assertEqual(resp_non_utf8.status_code, 400)

    def test_missing_required_form_fields(self) -> None:
        csv_body = b"symbol,recorded_at,open,high,low,close,volume\n"

        missing_type = self.client.post(
            "/api/market-data/import",
            data={"data_source": "yfinance"},
            files={"file": ("prices.csv", csv_body, "text/csv")},
        )
        self.assertEqual(missing_type.status_code, 422)

        missing_source = self.client.post(
            "/api/market-data/import",
            data={"data_type": "historical"},
            files={"file": ("prices.csv", csv_body, "text/csv")},
        )
        self.assertEqual(missing_source.status_code, 422)

    def test_invalid_data_type(self) -> None:
        csv_body = b"symbol,recorded_at,open,high,low,close,volume\n"
        resp = self.client.post(
            "/api/market-data/import",
            data={"data_source": "yfinance", "data_type": "intraday"},
            files={"file": ("prices.csv", csv_body, "text/csv")},
        )
        self.assertEqual(resp.status_code, 400)
        self.assertIn("Invalid data_type", resp.json()["detail"])

    def test_file_exceeding_5mb_is_rejected(self) -> None:
        oversized = b"a" * (MAX_UPLOAD_BYTES + 1)
        resp = self.client.post(
            "/api/market-data/import",
            data={"data_source": "yfinance", "data_type": "historical"},
            files={"file": ("huge.csv", oversized, "text/csv")},
        )
        self.assertEqual(resp.status_code, 413)

    def test_temp_file_cleanup_on_success_and_failure(self) -> None:
        real_named_temp = tempfile.NamedTemporaryFile

        def scoped_named_temp(*args, **kwargs):
            kwargs["dir"] = str(self.upload_tmp_dir)
            return real_named_temp(*args, **kwargs)

        valid_csv = (
            "symbol,recorded_at,open,high,low,close,volume\n"
            "TCS,2026-12-15,4100.0,4150.0,4090.0,4140.0,85000\n"
        ).encode("utf-8")

        with patch("app.routes.market_data.tempfile.NamedTemporaryFile", side_effect=scoped_named_temp):
            ok_resp = self.client.post(
                "/api/market-data/import",
                data={"data_source": "yfinance", "data_type": "historical"},
                files={"file": ("user_supplied_name.csv", valid_csv, "text/csv")},
            )
            self.assertEqual(ok_resp.status_code, 200)
            self.assertEqual(list(self.upload_tmp_dir.iterdir()), [])

            # Trigger ValueError from missing CSV columns
            bad_header_csv = b"symbol,recorded_at\nTCS,2026-12-15\n"
            bad_resp = self.client.post(
                "/api/market-data/import",
                data={"data_source": "yfinance", "data_type": "historical"},
                files={"file": ("bad_header.csv", bad_header_csv, "text/csv")},
            )
            self.assertEqual(bad_resp.status_code, 400)
            self.assertEqual(list(self.upload_tmp_dir.iterdir()), [])

            # Trigger unexpected sqlite3.Error and verify safe error + cleanup
            with patch(
                "app.routes.market_data.ingest_stock_csv",
                side_effect=sqlite3.OperationalError("internal path C:\\secret\\db"),
            ):
                err_resp = self.client.post(
                    "/api/market-data/import",
                    data={"data_source": "yfinance", "data_type": "historical"},
                    files={"file": ("db_fail.csv", valid_csv, "text/csv")},
                )
            self.assertEqual(err_resp.status_code, 500)
            self.assertNotIn("C:\\secret", err_resp.json()["detail"])
            self.assertEqual(list(self.upload_tmp_dir.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
