"""Unit tests for the provider-independent stock CSV ingestion service."""

from datetime import datetime
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.database import get_connection, init_db
from app.services.stock_csv_ingestion import ingest_stock_csv


class StockCsvIngestionTests(unittest.TestCase):
    """Tests for CSV validation, deduplication, and transactional persistence."""

    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.base_path = Path(self.temp_dir.name)
        self.db_path = self.base_path / "ingestion_test.db"
        init_db(self.db_path)

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def _write_csv(self, filename: str, content: str) -> Path:
        csv_file = self.base_path / filename
        csv_file.write_text(content.strip() + "\n", encoding="utf-8")
        return csv_file

    def test_valid_csv_import(self) -> None:
        csv_file = self._write_csv(
            "valid.csv",
            """
            symbol,recorded_at,open,high,low,close,volume
            hdfcbank,2026-12-15,1640.0,1660.0,1635.0,1652.5,120000
            TCS,2026-12-15,4100.0,4150.0,4090.0,4140.0,85000
            """,
        )

        result = ingest_stock_csv(
            csv_path=csv_file,
            data_source="yfinance",
            data_type="historical",
            db_path=self.db_path,
        )

        self.assertEqual(result.total_rows, 2)
        self.assertEqual(result.inserted_count, 2)
        self.assertEqual(result.skipped_count, 0)
        self.assertEqual(result.rejected_count, 0)

        conn = get_connection(self.db_path)
        try:
            rows = conn.execute(
                "SELECT s.*, c.symbol FROM stock_data s "
                "JOIN companies c ON c.id = s.company_id "
                "ORDER BY s.id ASC;"
            ).fetchall()
            self.assertEqual(len(rows), 2)
            self.assertEqual(rows[0]["symbol"], "HDFCBANK")
            self.assertEqual(rows[0]["price"], 1652.5)
            self.assertEqual(rows[0]["open_price"], 1640.0)
            self.assertEqual(rows[0]["high_price"], 1660.0)
            self.assertEqual(rows[0]["low_price"], 1635.0)
            self.assertEqual(rows[0]["close_price"], 1652.5)
            self.assertEqual(rows[0]["volume"], 120000)
            self.assertEqual(rows[0]["data_source"], "yfinance")
            self.assertEqual(rows[0]["data_type"], "historical")
            # Verify collected_at is a valid UTC ISO timestamp.
            parsed_collected = datetime.fromisoformat(rows[0]["collected_at"])
            self.assertIsNotNone(parsed_collected.tzinfo)
        finally:
            conn.close()

    def test_unknown_company_symbol_is_rejected(self) -> None:
        csv_file = self._write_csv(
            "unknown_symbol.csv",
            """
            symbol,recorded_at,open,high,low,close,volume
            UNKNOWNCO,2026-12-15,100.0,110.0,95.0,105.0,1000
            INFY,2026-12-15,1800.0,1820.0,1790.0,1810.0,50000
            """,
        )

        result = ingest_stock_csv(
            csv_path=csv_file,
            data_source="csv_upload",
            data_type="historical",
            db_path=self.db_path,
        )

        self.assertEqual(result.total_rows, 2)
        self.assertEqual(result.inserted_count, 1)
        self.assertEqual(result.rejected_count, 1)
        self.assertEqual(result.rejected_rows[0].symbol, "UNKNOWNCO")
        self.assertIn("Unknown company symbol", result.rejected_rows[0].reason)

    def test_invalid_or_missing_values_are_rejected(self) -> None:
        csv_file = self._write_csv(
            "invalid_values.csv",
            """
            symbol,recorded_at,open,high,low,close,volume
            TCS,not-a-date,4100.0,4150.0,4090.0,4140.0,85000
            TCS,2026-12-15,-10.0,4150.0,4090.0,4140.0,85000
            TCS,2026-12-15,4100.0,,4090.0,4140.0,85000
            TCS,2026-12-15,4100.0,4150.0,4090.0,4140.0,-5
            """,
        )

        result = ingest_stock_csv(
            csv_path=csv_file,
            data_source="csv_upload",
            data_type="historical",
            db_path=self.db_path,
        )

        self.assertEqual(result.total_rows, 4)
        self.assertEqual(result.inserted_count, 0)
        self.assertEqual(result.rejected_count, 4)

    def test_missing_required_csv_column_raises_value_error(self) -> None:
        csv_file = self._write_csv(
            "missing_col.csv",
            """
            symbol,recorded_at,open,high,low,close
            TCS,2026-12-15,4100.0,4150.0,4090.0,4140.0
            """,
        )

        with self.assertRaises(ValueError) as ctx:
            ingest_stock_csv(
                csv_path=csv_file,
                data_source="csv_upload",
                data_type="historical",
                db_path=self.db_path,
            )
        self.assertIn("volume", str(ctx.exception))

    def test_inconsistent_ohlc_values_are_rejected(self) -> None:
        csv_file = self._write_csv(
            "bad_ohlc.csv",
            """
            symbol,recorded_at,open,high,low,close,volume
            ITC,2026-12-15,450.0,440.0,445.0,442.0,10000
            ITC,2026-12-15,470.0,460.0,440.0,450.0,10000
            ITC,2026-12-15,450.0,460.0,440.0,430.0,10000
            """,
        )

        result = ingest_stock_csv(
            csv_path=csv_file,
            data_source="csv_upload",
            data_type="historical",
            db_path=self.db_path,
        )

        self.assertEqual(result.total_rows, 3)
        self.assertEqual(result.inserted_count, 0)
        self.assertEqual(result.rejected_count, 3)
        for rejected in result.rejected_rows:
            self.assertIn("Inconsistent OHLC", rejected.reason)

    def test_duplicate_observations_are_skipped_without_crashing(self) -> None:
        csv_file = self._write_csv(
            "dups.csv",
            """
            symbol,recorded_at,open,high,low,close,volume
            RELIANCE,2026-12-15,2500.0,2530.0,2490.0,2520.0,200000
            """,
        )

        first = ingest_stock_csv(
            csv_path=csv_file,
            data_source="yfinance",
            data_type="historical",
            db_path=self.db_path,
        )
        second = ingest_stock_csv(
            csv_path=csv_file,
            data_source="yfinance",
            data_type="historical",
            db_path=self.db_path,
        )
        third_other_source = ingest_stock_csv(
            csv_path=csv_file,
            data_source="nse_research",
            data_type="historical",
            db_path=self.db_path,
        )

        self.assertEqual(first.inserted_count, 1)
        self.assertEqual(first.skipped_count, 0)

        self.assertEqual(second.inserted_count, 0)
        self.assertEqual(second.skipped_count, 1)
        self.assertEqual(second.rejected_count, 0)

        self.assertEqual(third_other_source.inserted_count, 1)

    def test_invalid_data_type_raises_value_error(self) -> None:
        csv_file = self._write_csv(
            "valid_type_test.csv",
            """
            symbol,recorded_at,open,high,low,close,volume
            TCS,2026-12-15,4100.0,4150.0,4090.0,4140.0,85000
            """,
        )

        with self.assertRaises(ValueError):
            ingest_stock_csv(
                csv_path=csv_file,
                data_source="yfinance",
                data_type="intraday",
                db_path=self.db_path,
            )

    def test_database_rollback_on_unexpected_error(self) -> None:
        csv_file = self._write_csv(
            "rollback.csv",
            """
            symbol,recorded_at,open,high,low,close,volume
            TCS,2026-12-15,4100.0,4150.0,4090.0,4140.0,85000
            INFY,2026-12-15,1800.0,1820.0,1790.0,1810.0,50000
            """,
        )

        real_conn = get_connection(self.db_path)

        class FailingCursorWrapper:
            """Allow the company lookup + 1st insert, then fail on the 2nd insert."""

            def __init__(self, inner: sqlite3.Cursor) -> None:
                self._inner = inner
                self._insert_calls = 0

            def execute(self, sql: str, params=()):
                if "INSERT INTO stock_data" in sql:
                    self._insert_calls += 1
                    if self._insert_calls == 2:
                        raise sqlite3.OperationalError("Simulated disk I/O failure")
                return self._inner.execute(sql, params)

            def __getattr__(self, name: str):
                return getattr(self._inner, name)

        class FailingConnectionWrapper:
            def __init__(self, inner: sqlite3.Connection) -> None:
                self._inner = inner

            def cursor(self):
                return FailingCursorWrapper(self._inner.cursor())

            def __getattr__(self, name: str):
                return getattr(self._inner, name)

        wrapped_conn = FailingConnectionWrapper(real_conn)
        with patch(
            "app.services.stock_csv_ingestion.get_connection",
            return_value=wrapped_conn,
        ):
            with self.assertRaises(sqlite3.OperationalError):
                ingest_stock_csv(
                    csv_path=csv_file,
                    data_source="yfinance",
                    data_type="historical",
                    db_path=self.db_path,
                )

        # Verify transaction rolled back and 0 rows were committed.
        check_conn = get_connection(self.db_path)
        try:
            count = check_conn.execute("SELECT COUNT(*) FROM stock_data;").fetchone()[0]
            self.assertEqual(count, 0)
        finally:
            check_conn.close()

    def test_non_duplicate_integrity_error_raises_and_rolls_back(self) -> None:
        csv_file = self._write_csv(
            "fk_integrity_error.csv",
            """
            symbol,recorded_at,open,high,low,close,volume
            TCS,2026-12-15,4100.0,4150.0,4090.0,4140.0,85000
            INFY,2026-12-15,1800.0,1820.0,1790.0,1810.0,50000
            """,
        )

        # Map INFY to a nonexistent company_id to trigger a FOREIGN KEY IntegrityError
        # on the 2nd row after TCS succeeds on the 1st row.
        conn = get_connection(self.db_path)
        try:
            tcs_id = conn.execute(
                "SELECT id FROM companies WHERE symbol = 'TCS';"
            ).fetchone()[0]
        finally:
            conn.close()

        with patch(
            "app.services.stock_csv_ingestion._load_company_symbol_map",
            return_value={"TCS": tcs_id, "INFY": 999999},
        ):
            with self.assertRaises(sqlite3.IntegrityError):
                ingest_stock_csv(
                    csv_path=csv_file,
                    data_source="yfinance",
                    data_type="historical",
                    db_path=self.db_path,
                )

        # Verify the 1st row (TCS) was rolled back and not committed.
        check_conn = get_connection(self.db_path)
        try:
            count = check_conn.execute("SELECT COUNT(*) FROM stock_data;").fetchone()[0]
            self.assertEqual(count, 0)
        finally:
            check_conn.close()


if __name__ == "__main__":
    unittest.main()
