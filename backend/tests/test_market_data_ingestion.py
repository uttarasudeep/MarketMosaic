"""Mocked unit tests for Yahoo Finance historical OHLCV ingestion."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import sys
import tempfile
import unittest

import httpx

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.database import get_connection, init_db  # noqa: E402
from app.services.market_data_ingestion import (  # noqa: E402
    DEFAULT_DATA_SOURCE,
    DEFAULT_DATA_TYPE,
    NSE_TO_YAHOO_TICKERS,
    MarketDataProviderError,
    ingest_historical_market_data,
    parse_yahoo_chart_payload,
)


def _ts(year: int, month: int, day: int) -> int:
    return int(datetime(year, month, day, 3, 45, tzinfo=timezone.utc).timestamp())


def _sample_chart_payload(
    *,
    timestamps: list[int],
    opens: list[float | None],
    highs: list[float | None],
    lows: list[float | None],
    closes: list[float | None],
    volumes: list[int | None],
) -> dict:
    return {
        "chart": {
            "result": [
                {
                    "timestamp": timestamps,
                    "indicators": {
                        "quote": [
                            {
                                "open": opens,
                                "high": highs,
                                "low": lows,
                                "close": closes,
                                "volume": volumes,
                            }
                        ]
                    },
                }
            ],
            "error": None,
        }
    }


class MarketDataIngestionTests(unittest.TestCase):
    """Tests for parsing, validation, deduplication, and provider error handling."""

    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "test_ingest_ohlcv.db"
        init_db(self.db_path)

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_all_eight_companies_have_explicit_yahoo_nse_tickers(self) -> None:
        expected = {
            "HDFCBANK",
            "ICICIBANK",
            "TCS",
            "INFY",
            "RELIANCE",
            "TATAMOTORS",
            "ITC",
            "SUNPHARMA",
        }
        self.assertEqual(set(NSE_TO_YAHOO_TICKERS.keys()), expected)
        for ticker in NSE_TO_YAHOO_TICKERS.values():
            self.assertTrue(ticker.endswith(".NS"))

    def test_ingests_valid_bars_and_deduplicates_on_rerun(self) -> None:
        payload = _sample_chart_payload(
            timestamps=[_ts(2026, 12, 16), _ts(2026, 12, 17)],
            opens=[3900.0, 3950.0],
            highs=[3980.0, 4010.0],
            lows=[3890.0, 3940.0],
            closes=[3960.0, 4000.0],
            volumes=[1000000, 1200000],
        )

        def handler(_: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json=payload)

        with httpx.Client(transport=httpx.MockTransport(handler)) as mock_http:
            first = ingest_historical_market_data(
                db_path=self.db_path,
                symbol="TCS",
                http_client=mock_http,
                sleep_fn=lambda _: None,
            )
            second = ingest_historical_market_data(
                db_path=self.db_path,
                symbol="TCS",
                http_client=mock_http,
                sleep_fn=lambda _: None,
            )

        self.assertEqual(first.companies_succeeded, 1)
        self.assertEqual(first.total_fetched, 2)
        self.assertEqual(first.total_inserted, 2)
        self.assertEqual(first.total_skipped, 0)
        self.assertEqual(first.total_rejected, 0)
        report = first.company_reports[0]
        self.assertEqual(report.yahoo_ticker, "TCS.NS")
        self.assertEqual(report.earliest_date, "2026-12-16")
        self.assertEqual(report.latest_date, "2026-12-17")

        # Re-run skips duplicates without duplicating rows
        self.assertEqual(second.total_inserted, 0)
        self.assertEqual(second.total_skipped, 2)

        conn = get_connection(self.db_path)
        try:
            rows = conn.execute(
                "SELECT price, close_price, data_source, data_type FROM stock_data ORDER BY recorded_at;"
            ).fetchall()
            self.assertEqual(len(rows), 2)
            self.assertEqual(rows[0]["price"], rows[0]["close_price"])
            self.assertEqual(rows[0]["data_source"], DEFAULT_DATA_SOURCE)
            self.assertEqual(rows[0]["data_type"], DEFAULT_DATA_TYPE)
        finally:
            conn.close()

    def test_rejects_null_and_inconsistent_bars_without_fabricating(self) -> None:
        payload = _sample_chart_payload(
            timestamps=[
                _ts(2026, 12, 15),  # valid
                _ts(2026, 12, 16),  # null close
                _ts(2026, 12, 17),  # low > high
                _ts(2026, 12, 18),  # negative volume
            ],
            opens=[100.0, 101.0, 102.0, 103.0],
            highs=[105.0, 106.0, 100.0, 108.0],
            lows=[98.0, 99.0, 104.0, 100.0],
            closes=[103.0, None, 102.0, 105.0],
            volumes=[50000, 60000, 70000, -10],
        )

        def handler(_: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json=payload)

        with httpx.Client(transport=httpx.MockTransport(handler)) as mock_http:
            summary = ingest_historical_market_data(
                db_path=self.db_path,
                symbol="INFY",
                http_client=mock_http,
                sleep_fn=lambda _: None,
            )

        self.assertEqual(summary.total_fetched, 4)
        self.assertEqual(summary.total_inserted, 1)
        self.assertEqual(summary.total_rejected, 3)

    def test_partial_success_handles_404_429_timeout_and_respects_delay(self) -> None:
        calls: list[str] = []
        sleeps: list[float] = []
        valid_payload = _sample_chart_payload(
            timestamps=[_ts(2026, 12, 17)],
            opens=[100.0],
            highs=[105.0],
            lows=[99.0],
            closes=[104.0],
            volumes=[100000],
        )

        def handler(request: httpx.Request) -> httpx.Response:
            path = request.url.path
            calls.append(path)
            if "ICICIBANK.NS" in path:
                return httpx.Response(429, json={})
            if "TMPV.NS" in path:
                return httpx.Response(404, json={})
            if "ITC.NS" in path:
                raise httpx.ReadTimeout("timeout", request=request)
            return httpx.Response(200, json=valid_payload)

        with httpx.Client(transport=httpx.MockTransport(handler)) as mock_http:
            summary = ingest_historical_market_data(
                db_path=self.db_path,
                request_delay_seconds=0.5,
                http_client=mock_http,
                sleep_fn=sleeps.append,
            )

        self.assertEqual(len(calls), 8)
        self.assertEqual(len(sleeps), 7)
        self.assertEqual(summary.companies_succeeded, 5)
        self.assertEqual(summary.companies_failed, 3)
        self.assertEqual(summary.total_inserted, 5)

    def test_invalid_json_and_chart_error_raise_provider_error(self) -> None:
        with self.assertRaises(MarketDataProviderError):
            parse_yahoo_chart_payload(
                {"chart": {"result": None, "error": {"description": "No data found"}}},
                ticker="BAD.NS",
            )
        with self.assertRaises(MarketDataProviderError):
            parse_yahoo_chart_payload([], ticker="BAD.NS")

    def test_volume_validation_accepts_integers_and_rejects_fractional_or_invalid_values(self) -> None:
        from app.services.market_data_ingestion import _validate_non_negative_volume

        self.assertEqual(_validate_non_negative_volume(0), 0)
        self.assertEqual(_validate_non_negative_volume(123456), 123456)
        self.assertEqual(_validate_non_negative_volume(500.0), 500)

        invalid_values = [
            123.5,
            0.01,
            -1,
            -10.0,
            None,
            True,
            False,
            float("nan"),
            float("inf"),
            float("-inf"),
            "100",
        ]
        for bad in invalid_values:
            with self.subTest(volume=bad):
                with self.assertRaises(ValueError):
                    _validate_non_negative_volume(bad)
