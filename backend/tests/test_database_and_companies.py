"""Unit and integration tests for the MarketMosaic sqlite3 database and companies API."""

from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

# Ensure `backend/` is on sys.path so `app.*` imports resolve regardless of cwd.
BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.config import settings
from app.database import INITIAL_COMPANIES, get_connection, init_db


class DatabaseLayerTests(unittest.TestCase):
    """Tests for raw sqlite3 initialization, schema, constraints, and seeding."""

    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "nested" / "test_marketmosaic.db"

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_database_file_and_tables_created(self) -> None:
        init_db(self.db_path)
        self.assertTrue(self.db_path.exists())

        conn = get_connection(self.db_path)
        try:
            rows = conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table';"
            ).fetchall()
            table_names = {row["name"] for row in rows}
            expected_tables = {
                "companies",
                "stock_data",
                "news_articles",
                "sentiment_results",
                "risk_assessments",
            }
            self.assertTrue(expected_tables.issubset(table_names))

            index_rows = conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'index';"
            ).fetchall()
            index_names = {row["name"] for row in index_rows}
            expected_indexes = {
                "idx_stock_data_company_id",
                "idx_stock_data_recorded_at",
                "idx_stock_data_unique_observation",
                "idx_news_articles_company_id",
                "idx_news_articles_published_at",
                "idx_sentiment_results_article_id",
                "idx_risk_assessments_article_id",
            }
            self.assertTrue(expected_indexes.issubset(index_names))

            stock_columns = {
                row["name"]
                for row in conn.execute("PRAGMA table_info(stock_data);").fetchall()
            }
            expected_stock_columns = {
                "id",
                "company_id",
                "price",
                "open_price",
                "high_price",
                "low_price",
                "close_price",
                "volume",
                "recorded_at",
                "collected_at",
                "data_source",
                "data_type",
            }
            self.assertEqual(stock_columns, expected_stock_columns)
        finally:
            conn.close()

    def test_repeated_init_does_not_duplicate_companies(self) -> None:
        init_db(self.db_path)
        init_db(self.db_path)

        conn = get_connection(self.db_path)
        try:
            count_row = conn.execute("SELECT COUNT(*) AS total FROM companies;").fetchone()
            self.assertEqual(count_row["total"], len(INITIAL_COMPANIES))

            symbols = {
                row["symbol"]
                for row in conn.execute("SELECT symbol FROM companies;").fetchall()
            }
            self.assertEqual(
                symbols,
                {
                    "HDFCBANK",
                    "ICICIBANK",
                    "TCS",
                    "INFY",
                    "RELIANCE",
                    "TATAMOTORS",
                    "ITC",
                    "SUNPHARMA",
                },
            )
        finally:
            conn.close()

    def test_foreign_key_enforcement(self) -> None:
        init_db(self.db_path)
        conn = get_connection(self.db_path)
        try:
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute(
                    "INSERT INTO stock_data "
                    "(company_id, price, volume, recorded_at, data_source, data_type) "
                    "VALUES (?, ?, ?, ?, ?, ?);",
                    (99999, 100.0, 10, "2026-01-01T00:00:00Z", "test", "historical"),
                )
        finally:
            conn.close()

    def test_legacy_stock_data_migration_preserves_records_and_is_idempotent(self) -> None:
        # Simulate an existing pre-migration database with the original 7 columns.
        conn = get_connection(self.db_path)
        try:
            conn.execute(
                """
                CREATE TABLE companies (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    symbol TEXT NOT NULL UNIQUE,
                    exchange TEXT NOT NULL,
                    sector TEXT,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );
                """
            )
            conn.execute(
                """
                CREATE TABLE stock_data (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    company_id INTEGER NOT NULL,
                    price REAL NOT NULL,
                    volume INTEGER,
                    recorded_at TIMESTAMP NOT NULL,
                    data_source TEXT NOT NULL,
                    data_type TEXT NOT NULL CHECK(data_type IN ('live', 'delayed', 'historical')),
                    FOREIGN KEY(company_id) REFERENCES companies(id)
                );
                """
            )
            conn.execute(
                "INSERT INTO companies (name, symbol, exchange, sector) VALUES (?, ?, ?, ?);",
                ("HDFC Bank", "HDFCBANK", "NSE", "Financial Services"),
            )
            conn.execute(
                "INSERT INTO stock_data "
                "(company_id, price, volume, recorded_at, data_source, data_type) "
                "VALUES (?, ?, ?, ?, ?, ?);",
                (1, 1650.25, 120000, "2026-12-15", "nse_archive", "historical"),
            )
            conn.commit()
        finally:
            conn.close()

        # Run init_db twice to verify migration and idempotency.
        init_db(self.db_path)
        init_db(self.db_path)

        conn = get_connection(self.db_path)
        try:
            col_names = [
                row["name"]
                for row in conn.execute("PRAGMA table_info(stock_data);").fetchall()
            ]
            self.assertEqual(len(col_names), len(set(col_names)))
            for expected_col in (
                "open_price",
                "high_price",
                "low_price",
                "close_price",
                "collected_at",
            ):
                self.assertIn(expected_col, col_names)

            row = conn.execute("SELECT * FROM stock_data WHERE id = 1;").fetchone()
            self.assertIsNotNone(row)
            self.assertEqual(row["price"], 1650.25)
            self.assertEqual(row["volume"], 120000)
            self.assertEqual(row["recorded_at"], "2026-12-15")
            self.assertEqual(row["data_source"], "nse_archive")
            self.assertEqual(row["data_type"], "historical")
            self.assertIsNone(row["open_price"])
            self.assertIsNone(row["high_price"])
            self.assertIsNone(row["low_price"])
            self.assertIsNone(row["close_price"])
            self.assertIsNone(row["collected_at"])
        finally:
            conn.close()

    def test_stock_data_unique_observation_per_provider(self) -> None:
        init_db(self.db_path)
        conn = get_connection(self.db_path)
        try:
            conn.execute(
                "INSERT INTO stock_data "
                "(company_id, price, open_price, high_price, low_price, close_price, "
                "volume, recorded_at, collected_at, data_source, data_type) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);",
                (
                    1,
                    1650.0,
                    1640.0,
                    1660.0,
                    1635.0,
                    1650.0,
                    100000,
                    "2026-12-15",
                    "2026-12-16T10:00:00Z",
                    "yfinance",
                    "historical",
                ),
            )
            conn.commit()

            # Duplicate (company_id, recorded_at, data_source, data_type) must be rejected.
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute(
                    "INSERT INTO stock_data "
                    "(company_id, price, volume, recorded_at, data_source, data_type) "
                    "VALUES (?, ?, ?, ?, ?, ?);",
                    (1, 1651.0, 100500, "2026-12-15", "yfinance", "historical"),
                )

            # Different data_source for the same company_id, recorded_at, data_type is allowed.
            conn.execute(
                "INSERT INTO stock_data "
                "(company_id, price, open_price, high_price, low_price, close_price, "
                "volume, recorded_at, collected_at, data_source, data_type) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);",
                (
                    1,
                    1650.5,
                    1640.0,
                    1660.0,
                    1635.0,
                    1650.5,
                    100200,
                    "2026-12-15",
                    "2026-12-16T10:05:00Z",
                    "nse_research",
                    "historical",
                ),
            )
            conn.commit()
            count = conn.execute("SELECT COUNT(*) FROM stock_data;").fetchone()[0]
            self.assertEqual(count, 2)
        finally:
            conn.close()


class CompaniesApiTests(unittest.TestCase):
    """Integration tests for FastAPI /api/companies endpoints (requires fastapi)."""

    @classmethod
    def setUpClass(cls) -> None:
        try:
            from fastapi.testclient import TestClient  # noqa: F401
        except ModuleNotFoundError as exc:
            raise unittest.SkipTest(
                "FastAPI/TestClient not installed in this environment."
            ) from exc

    def setUp(self) -> None:
        from fastapi.testclient import TestClient
        from app.database import get_db
        from app.main import app

        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "api_test.db"
        init_db(self.db_path)

        def override_get_db():
            conn = get_connection(self.db_path)
            try:
                yield conn
            finally:
                conn.close()

        app.dependency_overrides[get_db] = override_get_db
        self.app = app
        self.client = TestClient(app)

    def tearDown(self) -> None:
        self.app.dependency_overrides.clear()
        self.temp_dir.cleanup()

    def test_root_and_health_endpoints(self) -> None:
        root_resp = self.client.get("/")
        self.assertEqual(root_resp.status_code, 200)
        self.assertEqual(root_resp.json()["project"], settings.app_name)

        health_resp = self.client.get("/health")
        self.assertEqual(health_resp.status_code, 200)
        self.assertEqual(health_resp.json()["status"], "ok")

    def test_get_all_and_single_company(self) -> None:
        list_resp = self.client.get("/api/companies")
        self.assertEqual(list_resp.status_code, 200)
        companies = list_resp.json()
        self.assertEqual(len(companies), 8)

        first_id = companies[0]["id"]
        one_resp = self.client.get(f"/api/companies/{first_id}")
        self.assertEqual(one_resp.status_code, 200)
        self.assertEqual(one_resp.json()["symbol"], companies[0]["symbol"])

    def test_invalid_company_id_returns_404(self) -> None:
        resp = self.client.get("/api/companies/999999")
        self.assertEqual(resp.status_code, 404)

        del_resp = self.client.delete("/api/companies/999999")
        self.assertEqual(del_resp.status_code, 404)

    def test_create_and_delete_company(self) -> None:
        create_resp = self.client.post(
            "/api/companies",
            json={
                "name": "Larsen & Toubro",
                "symbol": "lt",
                "exchange": "nse",
                "sector": "Construction",
            },
        )
        self.assertEqual(create_resp.status_code, 201)
        created = create_resp.json()
        self.assertEqual(created["symbol"], "LT")
        self.assertEqual(created["exchange"], "NSE")

        dup_resp = self.client.post(
            "/api/companies",
            json={
                "name": "Larsen & Toubro Duplicate",
                "symbol": "LT",
                "exchange": "NSE",
            },
        )
        self.assertEqual(dup_resp.status_code, 409)

        del_resp = self.client.delete(f"/api/companies/{created['id']}")
        self.assertEqual(del_resp.status_code, 200)
        self.assertEqual(del_resp.json()["deleted_id"], created["id"])

    def test_delete_blocked_by_foreign_key(self) -> None:
        # Insert a temporary child row in the isolated test DB to verify FK protection.
        conn = get_connection(self.db_path)
        try:
            conn.execute(
                "INSERT INTO news_articles (company_id, headline, article_url) "
                "VALUES (?, ?, ?);",
                (1, "Test FK Headline", "https://example.com/fk-test"),
            )
            conn.commit()
        finally:
            conn.close()

        del_resp = self.client.delete("/api/companies/1")
        self.assertEqual(del_resp.status_code, 409)

    def test_sql_injection_protection(self) -> None:
        injection_name = "Test'); DROP TABLE companies;--"
        resp = self.client.post(
            "/api/companies",
            json={
                "name": injection_name,
                "symbol": "SQLTEST",
                "exchange": "NSE",
            },
        )
        self.assertEqual(resp.status_code, 201)
        self.assertEqual(resp.json()["name"], injection_name)

        # Verify the companies table is intact.
        list_resp = self.client.get("/api/companies")
        self.assertEqual(list_resp.status_code, 200)
        self.assertEqual(len(list_resp.json()), 9)


if __name__ == "__main__":
    unittest.main()
