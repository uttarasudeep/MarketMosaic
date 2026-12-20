"""Unit and API tests for GET /api/market-data and market_data_query service."""

from __future__ import annotations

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

from app.database import get_connection, init_db  # noqa: E402
from app.main import app  # noqa: E402
from app.routes.market_data import get_database_path  # noqa: E402


class MarketDataApiTests(unittest.TestCase):
    """Tests for filtering, validation, analytics reuse, and error handling."""

    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "test_market_data.db"
        init_db(self.db_path)

        def _override_db_path() -> Path:
            return self.db_path

        app.dependency_overrides[get_database_path] = _override_db_path
        self.client = TestClient(app)

    def tearDown(self) -> None:
        app.dependency_overrides.clear()
        self.temp_dir.cleanup()

    def _insert_bar(
        self,
        *,
        symbol: str,
        recorded_at: str,
        open_price: float,
        high_price: float,
        low_price: float,
        close_price: float,
        volume: int,
        data_source: str = "yahoo_finance_chart",
        data_type: str = "historical",
    ) -> None:
        conn = get_connection(self.db_path)
        try:
            company_id = int(
                conn.execute(
                    "SELECT id FROM companies WHERE symbol = ?;",
                    (symbol,),
                ).fetchone()["id"]
            )
            conn.execute(
                """
                INSERT INTO stock_data (
                    company_id, price, open_price, high_price, low_price,
                    close_price, volume, recorded_at, collected_at, data_source, data_type
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    company_id,
                    close_price,
                    open_price,
                    high_price,
                    low_price,
                    close_price,
                    volume,
                    recorded_at,
                    "2026-12-19T12:00:00Z",
                    data_source,
                    data_type,
                ),
            )
            conn.commit()
        finally:
            conn.close()

    def _seed_tcs_series(self) -> None:
        bars = [
            ("2026-12-10", 3900.0, 3950.0, 3890.0, 3920.0, 1000000),
            ("2026-12-11", 3925.0, 3980.0, 3910.0, 3960.0, 1100000),
            ("2026-12-12", 3960.0, 3990.0, 3930.0, 3940.0, 900000),
            ("2026-12-15", 3945.0, 4010.0, 3940.0, 4000.0, 1200000),
            ("2026-12-16", 4000.0, 4060.0, 3990.0, 4040.0, 1800000),
        ]
        # Insert out of order to verify chronological sorting
        for dt, o, h, l, c, v in reversed(bars):
            self._insert_bar(
                symbol="TCS",
                recorded_at=dt,
                open_price=o,
                high_price=h,
                low_price=l,
                close_price=c,
                volume=v,
            )

    def test_get_market_data_by_symbol_returns_chronological_bars_and_analytics(self) -> None:
        self._seed_tcs_series()

        resp = self.client.get("/api/market-data", params={"symbol": "tcs"})
        self.assertEqual(resp.status_code, 200)
        payload = resp.json()

        self.assertEqual(payload["symbol"], "TCS")
        self.assertEqual(payload["company_name"], "TCS")
        self.assertEqual(payload["total"], 5)
        self.assertEqual(payload["available_sources"], ["yahoo_finance_chart"])
        self.assertEqual(
            [item["recorded_at"] for item in payload["items"]],
            ["2026-12-10", "2026-12-11", "2026-12-12", "2026-12-15", "2026-12-16"],
        )

        # Verify reused financial_analytics output
        analytics = payload["analytics"]
        self.assertIsNotNone(analytics)
        self.assertEqual(analytics["observation_count"], 5)
        self.assertEqual(analytics["data_source"], "yahoo_finance_chart")
        self.assertAlmostEqual(analytics["price_metrics"]["latest_close_price"], 4040.0)
        self.assertAlmostEqual(analytics["price_metrics"]["previous_close_price"], 4000.0)
        self.assertAlmostEqual(analytics["price_metrics"]["daily_price_change"], 40.0)
        self.assertAlmostEqual(analytics["price_metrics"]["daily_return_pct"], 1.0)
        expected_sma5 = (3920.0 + 3960.0 + 3940.0 + 4000.0 + 4040.0) / 5.0
        self.assertAlmostEqual(analytics["price_metrics"]["sma_5"], expected_sma5)
        self.assertIsNone(analytics["price_metrics"]["sma_10"])
        self.assertEqual(analytics["volume_metrics"]["latest_volume"], 1800000)
        self.assertEqual(
            analytics["price_volume_analysis"]["classification"], "high_volume_up"
        )

    def test_include_analytics_false_omits_analytics(self) -> None:
        self._seed_tcs_series()
        resp = self.client.get(
            "/api/market-data",
            params={"symbol": "TCS", "include_analytics": "false"},
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["total"], 5)
        self.assertIsNone(resp.json()["analytics"])

    def test_date_range_filter_is_inclusive_and_supports_iso_timestamps(self) -> None:
        self._seed_tcs_series()
        self._insert_bar(
            symbol="TCS",
            recorded_at="2026-12-17T15:30:00+05:30",
            open_price=4040.0,
            high_price=4080.0,
            low_price=4020.0,
            close_price=4050.0,
            volume=1300000,
        )

        resp = self.client.get(
            "/api/market-data",
            params={
                "symbol": "TCS",
                "start_date": "2026-12-12",
                "end_date": "2026-12-17",
            },
        )
        self.assertEqual(resp.status_code, 200)
        payload = resp.json()
        self.assertEqual(payload["total"], 4)
        self.assertEqual(
            [item["recorded_at"][:10] for item in payload["items"]],
            ["2026-12-12", "2026-12-15", "2026-12-16", "2026-12-17"],
        )

    def test_filter_by_data_source_and_multiple_sources_guard(self) -> None:
        self._insert_bar(
            symbol="INFY",
            recorded_at="2026-12-15",
            open_price=1800.0,
            high_price=1820.0,
            low_price=1790.0,
            close_price=1810.0,
            volume=500000,
            data_source="source_a",
        )
        self._insert_bar(
            symbol="INFY",
            recorded_at="2026-12-15",
            open_price=1801.0,
            high_price=1821.0,
            low_price=1791.0,
            close_price=1811.0,
            volume=505000,
            data_source="source_b",
        )

        # Without data_source filter: returns both sources and skips analytics
        resp_all = self.client.get("/api/market-data", params={"symbol": "INFY"})
        self.assertEqual(resp_all.status_code, 200)
        data_all = resp_all.json()
        self.assertEqual(data_all["total"], 2)
        self.assertEqual(data_all["available_sources"], ["source_a", "source_b"])
        self.assertIsNone(data_all["analytics"])

        # With explicit data_source filter: isolates single source and computes analytics
        resp_a = self.client.get(
            "/api/market-data",
            params={"symbol": "INFY", "data_source": "source_a"},
        )
        self.assertEqual(resp_a.status_code, 200)
        data_a = resp_a.json()
        self.assertEqual(data_a["total"], 1)
        self.assertEqual(data_a["items"][0]["data_source"], "source_a")
        self.assertIsNotNone(data_a["analytics"])
        self.assertEqual(data_a["analytics"]["data_source"], "source_a")

    def test_filter_by_data_type(self) -> None:
        self._insert_bar(
            symbol="ITC",
            recorded_at="2026-12-15",
            open_price=460.0,
            high_price=470.0,
            low_price=455.0,
            close_price=465.0,
            volume=2000000,
            data_type="historical",
        )
        self._insert_bar(
            symbol="ITC",
            recorded_at="2026-12-16",
            open_price=465.0,
            high_price=472.0,
            low_price=462.0,
            close_price=470.0,
            volume=1500000,
            data_type="delayed",
        )

        resp = self.client.get(
            "/api/market-data",
            params={"symbol": "ITC", "data_type": "DELAYED"},
        )
        self.assertEqual(resp.status_code, 200)
        payload = resp.json()
        self.assertEqual(payload["total"], 1)
        self.assertEqual(payload["items"][0]["data_type"], "delayed")
        self.assertEqual(payload["analytics"]["data_type"], "delayed")

    def test_empty_dataset_and_empty_date_range_return_200(self) -> None:
        resp_empty = self.client.get("/api/market-data", params={"symbol": "HDFCBANK"})
        self.assertEqual(resp_empty.status_code, 200)
        payload = resp_empty.json()
        self.assertEqual(payload["symbol"], "HDFCBANK")
        self.assertEqual(payload["total"], 0)
        self.assertEqual(payload["items"], [])
        self.assertEqual(payload["available_sources"], [])
        self.assertEqual(payload["analytics"]["observation_count"], 0)

        self._seed_tcs_series()
        resp_range = self.client.get(
            "/api/market-data",
            params={
                "symbol": "TCS",
                "start_date": "2020-01-01",
                "end_date": "2020-01-10",
            },
        )
        self.assertEqual(resp_range.status_code, 200)
        self.assertEqual(resp_range.json()["total"], 0)
        self.assertEqual(resp_range.json()["items"], [])

    def test_query_without_symbol_returns_all_companies_without_analytics(self) -> None:
        self._insert_bar(
            symbol="TCS",
            recorded_at="2026-12-15",
            open_price=3900.0,
            high_price=3950.0,
            low_price=3890.0,
            close_price=3920.0,
            volume=1000000,
        )
        self._insert_bar(
            symbol="RELIANCE",
            recorded_at="2026-12-16",
            open_price=1250.0,
            high_price=1280.0,
            low_price=1240.0,
            close_price=1270.0,
            volume=3000000,
        )

        resp = self.client.get("/api/market-data")
        self.assertEqual(resp.status_code, 200)
        payload = resp.json()
        self.assertEqual(payload["total"], 2)
        self.assertIsNone(payload["symbol"])
        self.assertIsNone(payload["analytics"])
        self.assertEqual([item["symbol"] for item in payload["items"]], ["TCS", "RELIANCE"])

    def test_unknown_symbol_returns_404(self) -> None:
        resp = self.client.get("/api/market-data", params={"symbol": "DOESNOTEXIST"})
        self.assertEqual(resp.status_code, 404)
        self.assertIn("DOESNOTEXIST", resp.json()["detail"])

    def test_invalid_inputs_return_400(self) -> None:
        invalid_cases = [
            {"symbol": "   "},
            {"data_source": "  "},
            {"data_type": "intraday"},
            {"start_date": "19-12-2026"},
            {"end_date": "2026-13-45"},
            {"start_date": "2026-12-16", "end_date": "2026-12-10"},
            {"start_date": "   "},
        ]
        for params in invalid_cases:
            with self.subTest(params=params):
                resp = self.client.get("/api/market-data", params=params)
                self.assertEqual(resp.status_code, 400)

    def test_sqlite_error_returns_500_without_leaking_paths(self) -> None:
        with patch(
            "app.services.market_data_query.get_connection",
            side_effect=sqlite3.OperationalError(f"unable to open {self.db_path}"),
        ):
            resp = self.client.get("/api/market-data", params={"symbol": "TCS"})
        self.assertEqual(resp.status_code, 500)
        self.assertNotIn(str(self.db_path), resp.json()["detail"])
