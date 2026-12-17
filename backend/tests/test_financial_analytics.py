"""Unit tests for the MarketMosaic financial analytics service.

All tests use isolated temporary SQLite databases and explicitly synthetic
fixtures without modifying `backend/data/marketmosaic.db`.
"""

import math
from pathlib import Path
import statistics
import sys
import tempfile
import unittest

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.database import get_connection, init_db
from app.services.financial_analytics import (
    TRADING_DAYS_PER_YEAR,
    analyze_company_stock,
    classify_price_volume,
    compute_pearson_correlation,
)


class FinancialAnalyticsTests(unittest.TestCase):
    """Tests for source isolation, date normalization, and financial metrics."""

    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "analytics_test.db"
        init_db(self.db_path)

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def _insert_row(
        self,
        company_id: int,
        recorded_at: str,
        close_price: float | None,
        volume: int | None,
        price: float | None = None,
        data_source: str = "synthetic_fixture",
        data_type: str = "historical",
    ) -> None:
        effective_price = price if price is not None else (close_price if close_price is not None else 1.0)
        conn = get_connection(self.db_path)
        try:
            conn.execute(
                """
                INSERT INTO stock_data (
                    company_id, price, close_price, volume,
                    recorded_at, data_source, data_type
                ) VALUES (?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    company_id,
                    effective_price,
                    close_price,
                    volume,
                    recorded_at,
                    data_source,
                    data_type,
                ),
            )
            conn.commit()
        finally:
            conn.close()

    def test_exact_price_changes_smas_volatility_and_uses_close_price(self) -> None:
        # 21 synthetic observations so SMA 5/10/20 and previous-20 volume are all populated.
        # Set legacy `price` to a different number (9999.0) to prove `close_price` is used.
        closes = [float(100 + i * 2) for i in range(21)]  # 100, 102, ..., 140
        volumes = [1000 + i * 10 for i in range(20)] + [3000]  # latest=3000, prev20 avg=1095

        for i in range(21):
            day = f"2026-11-{i + 1:02d}"
            self._insert_row(
                company_id=1,
                recorded_at=day,
                close_price=closes[i],
                volume=volumes[i],
                price=9999.0,
            )

        summary = analyze_company_stock(
            company_id=1,
            data_type="historical",
            db_path=self.db_path,
        )

        self.assertEqual(summary.data_source, "synthetic_fixture")
        self.assertEqual(summary.observation_count, 21)
        self.assertEqual(summary.valid_price_count, 21)

        # Price metrics
        pm = summary.price_metrics
        self.assertAlmostEqual(pm.latest_close_price, 140.0)
        self.assertAlmostEqual(pm.previous_close_price, 138.0)
        self.assertAlmostEqual(pm.daily_price_change, 2.0)
        self.assertAlmostEqual(pm.daily_return_pct, (2.0 / 138.0) * 100.0)
        self.assertAlmostEqual(pm.sma_5, sum(closes[-5:]) / 5.0)
        self.assertAlmostEqual(pm.sma_10, sum(closes[-10:]) / 10.0)
        self.assertAlmostEqual(pm.sma_20, sum(closes[-20:]) / 20.0)

        # Historical volatility (decimal returns)
        expected_returns = [(b - a) / a for a, b in zip(closes, closes[1:])]
        expected_daily_vol = statistics.stdev(expected_returns)
        expected_ann_vol = expected_daily_vol * math.sqrt(TRADING_DAYS_PER_YEAR)
        self.assertEqual(summary.volatility_metrics.return_count, 20)
        self.assertAlmostEqual(summary.volatility_metrics.daily_volatility, expected_daily_vol)
        self.assertAlmostEqual(summary.volatility_metrics.annualized_volatility, expected_ann_vol)

        # Volume analysis & relative volume excluding current observation
        vm = summary.volume_metrics
        expected_prev_20_avg = sum(volumes[:20]) / 20.0
        self.assertEqual(vm.latest_volume, 3000)
        self.assertAlmostEqual(vm.average_volume, sum(volumes) / 21.0)
        self.assertAlmostEqual(vm.previous_20_avg_volume, expected_prev_20_avg)
        self.assertAlmostEqual(vm.relative_volume, 3000.0 / expected_prev_20_avg)
        self.assertEqual(vm.volume_change, 3000 - volumes[19])
        self.assertAlmostEqual(
            vm.volume_change_pct, ((3000 - volumes[19]) / volumes[19]) * 100.0
        )

        # Price-volume classification: return > 0 and rel_vol (~2.74) >= 1.2 -> high_volume_up
        self.assertEqual(summary.price_volume_analysis.classification, "high_volume_up")

    def test_price_volume_classifications(self) -> None:
        self.assertEqual(classify_price_volume(None, 1.5), "neutral")
        self.assertEqual(classify_price_volume(1.2, None), "neutral")
        self.assertEqual(classify_price_volume(0.0, 2.0), "neutral")
        self.assertEqual(classify_price_volume(1.5, 1.2), "high_volume_up")
        self.assertEqual(classify_price_volume(1.5, 1.19), "low_volume_up")
        self.assertEqual(classify_price_volume(-1.5, 1.25), "high_volume_down")
        self.assertEqual(classify_price_volume(-1.5, 0.8), "low_volume_down")

    def test_pearson_correlation(self) -> None:
        # Perfect linear relationship between |return_pct| and volume
        # Closes: 100 -> 101 (1%), 101 -> 103.02 (2%), 103.02 -> 106.1106 (3%), 106.1106 -> 110.355024 (4%)
        closes = [100.0, 101.0, 103.02, 106.1106, 110.355024]
        volumes = [1000, 1000, 2000, 3000, 4000]
        for idx, (c, v) in enumerate(zip(closes, volumes), start=1):
            self._insert_row(1, f"2026-12-{idx:02d}", c, v)

        summary = analyze_company_stock(1, db_path=self.db_path)
        self.assertEqual(summary.price_volume_analysis.paired_observation_count, 4)
        self.assertAlmostEqual(summary.price_volume_analysis.pearson_correlation, 1.0, places=6)

        # Zero variance -> None
        self.assertIsNone(compute_pearson_correlation([1.0, 1.0, 1.0], [100.0, 200.0, 300.0]))
        self.assertIsNone(compute_pearson_correlation([1.0, 2.0], [100.0, 200.0]))

    def test_multiple_data_sources_rejected_unless_specified(self) -> None:
        self._insert_row(1, "2026-12-01", 100.0, 1000, data_source="source_a")
        self._insert_row(1, "2026-12-01", 101.0, 1200, data_source="source_b")

        with self.assertRaises(ValueError) as ctx:
            analyze_company_stock(1, data_type="historical", db_path=self.db_path)
        self.assertIn("Multiple data sources", str(ctx.exception))

        summary_b = analyze_company_stock(
            1, data_type="historical", data_source="source_b", db_path=self.db_path
        )
        self.assertEqual(summary_b.data_source, "source_b")
        self.assertAlmostEqual(summary_b.price_metrics.latest_close_price, 101.0)

    def test_out_of_order_dates_and_mixed_timezones(self) -> None:
        # Insert out of order with naive, UTC Z, and +05:30 timestamps.
        self._insert_row(1, "2026-12-03T15:30:00+05:30", 120.0, 3000)  # 2026-12-03 10:00 UTC
        self._insert_row(1, "2026-12-01", 100.0, 1000)                 # 2026-12-01 00:00 UTC
        self._insert_row(1, "2026-12-02T00:00:00Z", 110.0, 2000)       # 2026-12-02 00:00 UTC

        summary = analyze_company_stock(1, db_path=self.db_path)
        self.assertEqual(summary.observation_count, 3)
        self.assertAlmostEqual(summary.price_metrics.previous_close_price, 110.0)
        self.assertAlmostEqual(summary.price_metrics.latest_close_price, 120.0)
        self.assertAlmostEqual(summary.price_metrics.daily_price_change, 10.0)

    def test_duplicate_market_dates_are_handled_explicitly(self) -> None:
        # Two different timestamp strings on the same UTC calendar date (2026-12-02).
        self._insert_row(1, "2026-12-01", 100.0, 1000)
        self._insert_row(1, "2026-12-02", 105.0, 1500)
        self._insert_row(1, "2026-12-02T15:30:00+05:30", 110.0, 2000)

        summary = analyze_company_stock(1, db_path=self.db_path)
        self.assertEqual(summary.observation_count, 2)
        self.assertEqual(summary.duplicate_dates_skipped, 1)
        self.assertAlmostEqual(summary.price_metrics.latest_close_price, 110.0)
        self.assertAlmostEqual(summary.price_metrics.daily_price_change, 10.0)

    def test_null_prices_and_volumes_are_not_treated_as_zero(self) -> None:
        self._insert_row(1, "2026-12-01", 100.0, 1000)
        self._insert_row(1, "2026-12-02", None, None, price=99.0)
        self._insert_row(1, "2026-12-03", 110.0, None)

        summary = analyze_company_stock(1, db_path=self.db_path)
        self.assertEqual(summary.observation_count, 3)
        self.assertEqual(summary.valid_price_count, 2)
        # Must NOT bridge across Day 2's NULL close_price to compute Day 3 vs Day 1.
        self.assertAlmostEqual(summary.price_metrics.latest_close_price, 110.0)
        self.assertIsNone(summary.price_metrics.previous_close_price)
        self.assertIsNone(summary.price_metrics.daily_price_change)
        self.assertIsNone(summary.price_metrics.daily_return_pct)
        self.assertEqual(summary.volatility_metrics.return_count, 0)
        self.assertIsNone(summary.volatility_metrics.daily_volatility)
        self.assertIsNone(summary.volume_metrics.latest_volume)
        self.assertAlmostEqual(summary.volume_metrics.average_volume, 1000.0)
        self.assertIsNone(summary.volume_metrics.relative_volume)
        self.assertEqual(summary.price_volume_analysis.classification, "neutral")

    def test_ist_utc_midnight_boundary(self) -> None:
        # 2026-12-14 (IST date-only)
        # 2026-12-15T00:00:00+05:30 -> 2026-12-14T18:30:00Z in UTC, but 2026-12-15 in IST
        # 2026-12-15T19:00:00Z -> 2026-12-16T00:30:00+05:30 in IST (next IST trading date)
        self._insert_row(1, "2026-12-15T19:00:00Z", 121.0, 3000)
        self._insert_row(1, "2026-12-14", 100.0, 1000)
        self._insert_row(1, "2026-12-15T00:00:00+05:30", 110.0, 2000)

        summary = analyze_company_stock(1, db_path=self.db_path)
        self.assertEqual(summary.observation_count, 3)
        self.assertEqual(summary.duplicate_dates_skipped, 0)
        self.assertAlmostEqual(summary.price_metrics.previous_close_price, 110.0)
        self.assertAlmostEqual(summary.price_metrics.latest_close_price, 121.0)
        self.assertAlmostEqual(summary.price_metrics.daily_price_change, 11.0)
        self.assertAlmostEqual(summary.price_metrics.daily_return_pct, 10.0)

    def test_previous_20_volume_window_excludes_older_and_current_rows(self) -> None:
        # 23 observations: oldest 2 have huge volume (999999) that must be excluded
        # from previous_20_avg_volume, and latest row (5000) must also be excluded.
        volumes = [999999, 999999] + [1000] * 20 + [2400]
        for i, vol in enumerate(volumes):
            self._insert_row(1, f"2026-10-{i + 1:02d}", float(100 + i), vol)

        summary = analyze_company_stock(1, db_path=self.db_path)
        vm = summary.volume_metrics
        self.assertEqual(summary.observation_count, 23)
        self.assertEqual(vm.latest_volume, 2400)
        self.assertAlmostEqual(vm.previous_20_avg_volume, 1000.0)
        self.assertAlmostEqual(vm.relative_volume, 2.4)

    def test_negative_pearson_correlation(self) -> None:
        # Strictly increasing |return_pct| paired with strictly decreasing volume -> r = -1.0
        closes = [100.0, 101.0, 103.02, 106.1106, 110.355024]
        volumes = [1000, 4000, 3000, 2000, 1000]
        for idx, (c, v) in enumerate(zip(closes, volumes), start=1):
            self._insert_row(1, f"2026-12-{idx:02d}", c, v)

        summary = analyze_company_stock(1, db_path=self.db_path)
        self.assertEqual(summary.price_volume_analysis.paired_observation_count, 4)
        self.assertAlmostEqual(summary.price_volume_analysis.pearson_correlation, -1.0, places=6)

    def test_invalid_data_type_and_single_observation(self) -> None:
        with self.assertRaises(ValueError):
            analyze_company_stock(1, data_type="intraday", db_path=self.db_path)

        self._insert_row(1, "2026-12-01", 250.0, 5000)
        one = analyze_company_stock(1, db_path=self.db_path)
        self.assertEqual(one.observation_count, 1)
        self.assertAlmostEqual(one.price_metrics.latest_close_price, 250.0)
        self.assertIsNone(one.price_metrics.previous_close_price)
        self.assertIsNone(one.price_metrics.daily_price_change)
        self.assertIsNone(one.price_metrics.daily_return_pct)
        self.assertIsNone(one.volatility_metrics.daily_volatility)
        self.assertEqual(one.volume_metrics.latest_volume, 5000)
        self.assertIsNone(one.volume_metrics.previous_20_avg_volume)
        self.assertIsNone(one.volume_metrics.relative_volume)
        self.assertEqual(one.price_volume_analysis.classification, "neutral")

    def test_insufficient_observations_and_zero_denominators(self) -> None:
        # 0 observations
        empty = analyze_company_stock(1, db_path=self.db_path)
        self.assertEqual(empty.observation_count, 0)
        self.assertIsNone(empty.price_metrics.latest_close_price)
        self.assertIsNone(empty.price_metrics.sma_5)
        self.assertIsNone(empty.volatility_metrics.daily_volatility)
        self.assertEqual(empty.price_volume_analysis.classification, "neutral")

        # 2 observations with zero previous close & zero volumes
        self._insert_row(1, "2026-12-01", 0.0, 0)
        self._insert_row(1, "2026-12-02", 10.0, 0)

        two_rows = analyze_company_stock(1, db_path=self.db_path)
        self.assertAlmostEqual(two_rows.price_metrics.daily_price_change, 10.0)
        self.assertIsNone(two_rows.price_metrics.daily_return_pct)
        self.assertIsNone(two_rows.price_metrics.sma_5)
        self.assertIsNone(two_rows.price_metrics.sma_10)
        self.assertIsNone(two_rows.price_metrics.sma_20)
        self.assertIsNone(two_rows.volatility_metrics.daily_volatility)
        self.assertIsNone(two_rows.volume_metrics.relative_volume)
        self.assertIsNone(two_rows.volume_metrics.volume_change_pct)
        self.assertEqual(two_rows.price_volume_analysis.classification, "neutral")


if __name__ == "__main__":
    unittest.main()
