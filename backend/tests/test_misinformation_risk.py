"""Unit tests for the explainable misinformation-risk scoring engine (Phase 1)."""

from __future__ import annotations

from pathlib import Path
import sys
import tempfile
import unittest

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.database import get_connection, init_db  # noqa: E402
from app.services.misinformation_risk import (  # noqa: E402
    DEFAULT_MIN_COVERAGE_THRESHOLD,
    INDICATOR_WEIGHTS,
    RiskFactorResult,
    aggregate_risk_factors,
    assess_article_risk,
    classify_risk_level,
    evaluate_extreme_sentiment,
    evaluate_source_metadata_completeness,
)


class MisinformationRiskEngineTests(unittest.TestCase):
    """Deterministic unit tests for risk indicators, IST alignment, coverage, and classification."""

    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "test_risk_engine.db"
        init_db(self.db_path)

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def _insert_article(
        self,
        *,
        company_id: int | None = 1,
        headline: str = "HDFC Bank posts steady quarterly deposit growth",
        content: str | None = "HDFC Bank reported steady deposit growth across retail branches in Q3.",
        publisher: str | None = "Business Standard",
        article_url: str = "https://example.com/hdfc-1",
        published_at: str | None = "2026-12-16T06:00:00Z",
    ) -> int:
        conn = get_connection(self.db_path)
        try:
            cur = conn.execute(
                """
                INSERT INTO news_articles (
                    company_id, headline, content, publisher, article_url, published_at, collected_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    company_id,
                    headline,
                    content,
                    publisher,
                    article_url,
                    published_at,
                    "2026-12-16T12:00:00Z",
                ),
            )
            conn.commit()
            return int(cur.lastrowid)
        finally:
            conn.close()

    def _insert_sentiment(
        self,
        *,
        article_id: int,
        positive: float,
        negative: float,
        neutral: float,
        predicted: str,
        analysed_at: str = "2026-12-16 12:05:00",
    ) -> None:
        conn = get_connection(self.db_path)
        try:
            conn.execute(
                """
                INSERT INTO sentiment_results (
                    article_id, model_name, positive_score, negative_score,
                    neutral_score, predicted_sentiment, analysed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    article_id,
                    "ProsusAI/finbert",
                    positive,
                    negative,
                    neutral,
                    predicted,
                    analysed_at,
                ),
            )
            conn.commit()
        finally:
            conn.close()

    def _insert_stock_bar(
        self,
        *,
        company_id: int = 1,
        recorded_at: str,
        close_price: float,
        data_source: str = "yfinance",
        data_type: str = "historical",
    ) -> None:
        conn = get_connection(self.db_path)
        try:
            conn.execute(
                """
                INSERT INTO stock_data (
                    company_id, price, open_price, high_price, low_price, close_price,
                    volume, recorded_at, collected_at, data_source, data_type
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    company_id,
                    close_price,
                    close_price,
                    close_price,
                    close_price,
                    close_price,
                    100000,
                    recorded_at,
                    "2026-12-18T00:00:00Z",
                    data_source,
                    data_type,
                ),
            )
            conn.commit()
        finally:
            conn.close()

    # ------------------------------------------------------------------
    # 1. Extreme Sentiment Formula & Boundary Tests
    # ------------------------------------------------------------------

    def test_extreme_sentiment_exact_boundaries_and_formula(self) -> None:
        # Neutral / balanced -> raw_extremity = 0.0 -> score = 0.0
        bal = evaluate_extreme_sentiment(
            {
                "positive_score": 0.25,
                "negative_score": 0.25,
                "neutral_score": 0.50,
                "predicted_sentiment": "neutral",
            }
        )
        self.assertEqual(bal.status, "normal")
        self.assertEqual(bal.score, 0.0)
        self.assertEqual(bal.evidence["raw_extremity"], 0.0)

        # Below pivot: pos=0.60, neg=0.10, neu=0.30 -> |0.5|*0.7 = 0.35 -> (0.35/0.65)*25 = 13.46
        below = evaluate_extreme_sentiment(
            {
                "positive_score": 0.60,
                "negative_score": 0.10,
                "neutral_score": 0.30,
                "predicted_sentiment": "positive",
            }
        )
        self.assertEqual(below.status, "normal")
        self.assertAlmostEqual(below.score or 0.0, 13.46, places=2)

        # Exact pivot: pos=0.65, neg=0.0, neu=0.0 -> raw_extremity = 0.65 -> 25.00
        # Wait: pos=0.65, neg=0.0, neu=0.35 -> 0.65*0.65 = 0.4225.
        # Use pos=0.80, neg=0.0, neu=0.1875 -> 0.8 * 0.8125 = 0.65 exactly!
        pivot = evaluate_extreme_sentiment(
            {
                "positive_score": 0.80,
                "negative_score": 0.0,
                "neutral_score": 0.1875,
                "predicted_sentiment": "positive",
            }
        )
        self.assertEqual(pivot.status, "normal")
        self.assertEqual(pivot.score, 25.0)

        # Extreme positive: pos=0.98, neg=0.01, neu=0.01 -> raw=0.97*0.99=0.9603
        # score = 25 + ((0.9603 - 0.65) / 0.35) * 75 = 91.49
        ext_pos = evaluate_extreme_sentiment(
            {
                "positive_score": 0.98,
                "negative_score": 0.01,
                "neutral_score": 0.01,
                "predicted_sentiment": "positive",
            }
        )
        self.assertEqual(ext_pos.status, "suspicious")
        self.assertAlmostEqual(ext_pos.score or 0.0, 91.49, places=2)
        self.assertIn("not proof of misinformation", ext_pos.reason.lower())

        # Extreme negative: pos=0.0, neg=1.0, neu=0.0 -> raw=1.0 -> score=100.0
        ext_neg = evaluate_extreme_sentiment(
            {
                "positive_score": 0.0,
                "negative_score": 1.0,
                "neutral_score": 0.0,
                "predicted_sentiment": "negative",
            }
        )
        self.assertEqual(ext_neg.status, "suspicious")
        self.assertEqual(ext_neg.score, 100.0)

    def test_extreme_sentiment_missing_or_null_is_unavailable(self) -> None:
        missing = evaluate_extreme_sentiment(None)
        self.assertEqual(missing.status, "unavailable")
        self.assertIsNone(missing.score)
        self.assertIsNotNone(missing.unavailable_reason)

        null_score = evaluate_extreme_sentiment(
            {
                "positive_score": 0.8,
                "negative_score": None,
                "neutral_score": 0.2,
                "predicted_sentiment": "positive",
            }
        )
        self.assertEqual(null_score.status, "unavailable")
        self.assertIsNone(null_score.score)

    # ------------------------------------------------------------------
    # 2. Sentiment-Price Divergence & IST Trading Window Alignment
    # ------------------------------------------------------------------

    def test_divergence_intraday_publication_uses_prior_and_same_day_close(self) -> None:
        # 2026-12-16 06:00 UTC == 11:30 IST (during market hours <= 15:30 IST)
        # Should compare 2026-12-15 close (C_pre=100) vs 2026-12-16 close (C_post=96 => -4.0%)
        article_id = self._insert_article(published_at="2026-12-16T06:00:00Z")
        self._insert_sentiment(
            article_id=article_id,
            positive=0.92,
            negative=0.04,
            neutral=0.04,
            predicted="positive",
        )
        self._insert_stock_bar(recorded_at="2026-12-15", close_price=100.0)
        self._insert_stock_bar(recorded_at="2026-12-16", close_price=96.0)
        self._insert_stock_bar(recorded_at="2026-12-17", close_price=105.0)

        res = assess_article_risk(article_id, db_path=self.db_path)
        div = next(f for f in res.risk_factors if f.name == "sentiment_price_divergence")

        self.assertEqual(div.status, "suspicious")
        self.assertEqual(div.evidence["alignment_case"], "trading_day_intraday_or_premarket")
        self.assertEqual(div.evidence["pre_market_date"], "2026-12-15")
        self.assertEqual(div.evidence["post_market_date"], "2026-12-16")
        self.assertAlmostEqual(div.evidence["aligned_return_pct"], -4.0, places=4)
        # |P| = 0.88, |R| = 4.0% => 0.88 * 100 = 88.0
        self.assertAlmostEqual(div.score or 0.0, 88.0, places=2)

    def test_divergence_after_market_close_uses_same_day_and_next_trading_close(self) -> None:
        # 2026-12-16 11:00 UTC == 16:30 IST (> 15:30 IST after close)
        # Should compare 2026-12-16 close (C_pre=100) vs 2026-12-17 close (C_post=103 => +3.0%)
        article_id = self._insert_article(published_at="2026-12-16T11:00:00Z")
        self._insert_sentiment(
            article_id=article_id,
            positive=0.90,
            negative=0.05,
            neutral=0.05,
            predicted="positive",
        )
        self._insert_stock_bar(recorded_at="2026-12-15", close_price=95.0)
        self._insert_stock_bar(recorded_at="2026-12-16", close_price=100.0)
        self._insert_stock_bar(recorded_at="2026-12-17", close_price=103.0)

        res = assess_article_risk(article_id, db_path=self.db_path)
        div = next(f for f in res.risk_factors if f.name == "sentiment_price_divergence")

        self.assertEqual(div.status, "normal")
        self.assertEqual(div.evidence["alignment_case"], "trading_day_after_close")
        self.assertEqual(div.evidence["pre_market_date"], "2026-12-16")
        self.assertEqual(div.evidence["post_market_date"], "2026-12-17")
        self.assertEqual(div.score, 0.0)  # Consistent positive sentiment & +3.0% return

    def test_divergence_weekend_or_holiday_bridges_to_adjacent_trading_days(self) -> None:
        # Published on Saturday 2026-12-12 09:00 UTC (14:30 IST, non-trading weekend)
        # Pre-close: Friday 2026-12-11 (200.0); Post-close: Monday 2026-12-14 (208.0 => +4.0%)
        article_id = self._insert_article(published_at="2026-12-12T09:00:00Z")
        self._insert_sentiment(
            article_id=article_id,
            positive=0.05,
            negative=0.90,
            neutral=0.05,
            predicted="negative",
        )
        self._insert_stock_bar(recorded_at="2026-12-11", close_price=200.0)
        self._insert_stock_bar(recorded_at="2026-12-14", close_price=208.0)

        res = assess_article_risk(article_id, db_path=self.db_path)
        div = next(f for f in res.risk_factors if f.name == "sentiment_price_divergence")

        self.assertEqual(div.status, "suspicious")
        self.assertEqual(div.evidence["alignment_case"], "non_trading_day_weekend_or_holiday")
        self.assertEqual(div.evidence["pre_market_date"], "2026-12-11")
        self.assertEqual(div.evidence["post_market_date"], "2026-12-14")
        # |P| = 0.85, |R| = 4.0% -> 85.0
        self.assertAlmostEqual(div.score or 0.0, 85.0, places=2)

    def test_divergence_unavailable_on_missing_post_close_or_multiple_sources(self) -> None:
        # Case A: Published after close with no subsequent trading day
        art_no_post = self._insert_article(
            article_url="https://example.com/no-post",
            published_at="2026-12-16T12:00:00Z",  # 17:30 IST
        )
        self._insert_sentiment(
            article_id=art_no_post,
            positive=0.85,
            negative=0.05,
            neutral=0.10,
            predicted="positive",
        )
        self._insert_stock_bar(recorded_at="2026-12-16", close_price=100.0, data_source="nse")

        res_no_post = assess_article_risk(art_no_post, db_path=self.db_path)
        div_no_post = next(
            f for f in res_no_post.risk_factors if f.name == "sentiment_price_divergence"
        )
        self.assertEqual(div_no_post.status, "unavailable")
        self.assertIsNone(div_no_post.score)

        # Case B: Multiple data sources for same company without explicit selection
        self._insert_stock_bar(recorded_at="2026-12-17", close_price=105.0, data_source="yfinance")
        res_multi = assess_article_risk(art_no_post, db_path=self.db_path)
        div_multi = next(
            f for f in res_multi.risk_factors if f.name == "sentiment_price_divergence"
        )
        self.assertEqual(div_multi.status, "unavailable")
        self.assertIn("Multiple data sources", div_multi.unavailable_reason or "")

        # Explicit data_source resolves ambiguity? Not if single source lacks both sides;
        # add 2026-12-17 to 'nse' and verify explicit data_source="nse" evaluates cleanly.
        self._insert_stock_bar(recorded_at="2026-12-17", close_price=104.0, data_source="nse")
        res_explicit = assess_article_risk(
            art_no_post, db_path=self.db_path, data_source="nse"
        )
        div_explicit = next(
            f for f in res_explicit.risk_factors if f.name == "sentiment_price_divergence"
        )
        self.assertEqual(div_explicit.status, "normal")
        self.assertEqual(div_explicit.evidence["data_source"], "nse")

    # ------------------------------------------------------------------
    # 3. Source Metadata Completeness
    # ------------------------------------------------------------------

    def test_metadata_completeness_handles_all_nullable_fields(self) -> None:
        complete = evaluate_source_metadata_completeness(
            {
                "publisher": "Mint",
                "published_at": "2026-12-16T06:00:00Z",
                "article_url": "https://example.com/mint-1",
                "content": "Valid article snippet.",
            }
        )
        self.assertEqual(complete.status, "normal")
        self.assertEqual(complete.score, 0.0)
        self.assertEqual(complete.evidence["missing_fields"], [])

        # Missing publisher (+35), published_at (+25), content (+15) = 75 -> suspicious
        incomplete = evaluate_source_metadata_completeness(
            {
                "publisher": None,
                "published_at": None,
                "article_url": "https://example.com/no-meta",
                "content": "   ",
            }
        )
        self.assertEqual(incomplete.status, "suspicious")
        self.assertEqual(incomplete.score, 75.0)
        self.assertEqual(
            incomplete.evidence["missing_fields"],
            ["publisher", "published_at", "content"],
        )

    # ------------------------------------------------------------------
    # 4. Duplicate & Repeated Content (Separate Required Cases)
    # ------------------------------------------------------------------

    def test_duplicate_indicator_insufficient_comparison_data(self) -> None:
        article_id = self._insert_article(
            company_id=2,
            headline="ICICI Bank launches digital SME portal",
            article_url="https://example.com/icici-only",
        )
        res = assess_article_risk(article_id, db_path=self.db_path)
        dup = next(f for f in res.risk_factors if f.name == "duplicate_or_repeated_content")
        self.assertEqual(dup.status, "unavailable")
        self.assertIsNone(dup.score)
        self.assertIn("Insufficient comparison", dup.unavailable_reason or "")

    def test_duplicate_indicator_exact_headline_duplicates_only(self) -> None:
        # Insert 1 target + 2 exact headline duplicates with distinct short bodies (below 5-token Jaccard min)
        target_id = self._insert_article(
            company_id=3,
            headline="TCS Q3 Update",
            content=None,
            article_url="https://example.com/tcs-a",
        )
        self._insert_article(
            company_id=3,
            headline="TCS Q3 Update",
            content=None,
            article_url="https://example.com/tcs-b",
        )
        self._insert_article(
            company_id=3,
            headline="tcs   q3 update!",
            content=None,
            article_url="https://example.com/tcs-c",
        )

        res = assess_article_risk(target_id, db_path=self.db_path)
        dup = next(f for f in res.risk_factors if f.name == "duplicate_or_repeated_content")

        self.assertEqual(dup.status, "suspicious")
        self.assertEqual(dup.evidence["exact_headline_duplicate_count"], 2)
        self.assertEqual(dup.evidence["max_jaccard_similarity"], 0.0)
        # 2 * 40 + 0 = 80.0
        self.assertEqual(dup.score, 80.0)

    def test_duplicate_indicator_high_jaccard_similarity_without_exact_headline(self) -> None:
        target_id = self._insert_article(
            company_id=4,
            headline="Infosys secures major European banking cloud transformation contract",
            content="Multi year digital core modernization deal announced in Bengaluru.",
            article_url="https://example.com/infy-a",
        )
        self._insert_article(
            company_id=4,
            headline="Infosys wins major European banking cloud transformation contract",
            content="Multi year digital core modernization deal announced in Bengaluru today.",
            article_url="https://example.com/infy-b",
        )

        res = assess_article_risk(target_id, db_path=self.db_path)
        dup = next(f for f in res.risk_factors if f.name == "duplicate_or_repeated_content")

        self.assertEqual(dup.evidence["exact_headline_duplicate_count"], 0)
        self.assertGreater(dup.evidence["max_jaccard_similarity"], 0.75)
        self.assertGreater(dup.score or 0.0, 20.0)

    def test_duplicate_indicator_exact_duplicate_and_high_jaccard_combined(self) -> None:
        shared_headline = "Reliance Industries expands green hydrogen manufacturing hub"
        shared_content = "Jamnagar clean energy investment accelerates this quarter across India."
        target_id = self._insert_article(
            company_id=5,
            headline=shared_headline,
            content=shared_content,
            article_url="https://example.com/ril-1",
        )
        self._insert_article(
            company_id=5,
            headline=shared_headline,
            content=shared_content,
            article_url="https://example.com/ril-2",
        )

        res = assess_article_risk(target_id, db_path=self.db_path)
        dup = next(f for f in res.risk_factors if f.name == "duplicate_or_repeated_content")

        # 1 exact duplicate (40.0) + Jaccard 1.0 (60.0) = 100.0
        self.assertEqual(dup.status, "suspicious")
        self.assertEqual(dup.evidence["exact_headline_duplicate_count"], 1)
        self.assertEqual(dup.evidence["max_jaccard_similarity"], 1.0)
        self.assertEqual(dup.score, 100.0)

    # ------------------------------------------------------------------
    # 5. Coverage Threshold, Insufficient Data & Classification Bands
    # ------------------------------------------------------------------

    def test_low_coverage_zero_score_returns_insufficient_data_not_low(self) -> None:
        # Only metadata completeness is available (weight 0.20 => 20% < 40% min coverage).
        # Even though metadata score is 0.0, risk_level MUST be "Insufficient Data".
        article_id = self._insert_article(
            company_id=6,
            headline="Tata Motors expands EV charging network",
            content="Detailed announcement on domestic EV infrastructure.",
            publisher="Mint",
            article_url="https://example.com/tatamotors-1",
            published_at="2026-12-16T06:00:00Z",
        )

        res = assess_article_risk(article_id, db_path=self.db_path)

        self.assertEqual(res.risk_score, 0.0)
        self.assertAlmostEqual(res.coverage_ratio, 0.20, places=4)
        self.assertEqual(res.min_coverage_threshold, DEFAULT_MIN_COVERAGE_THRESHOLD)
        self.assertFalse(res.is_sufficient_coverage)
        self.assertEqual(res.risk_level, "Insufficient Data")
        self.assertEqual(res.indicators_evaluated, 1)
        self.assertEqual(res.evaluated_indicator_names, ("source_metadata_completeness",))
        self.assertIn("Insufficient Data", res.explanation)

        pub = next(f for f in res.risk_factors if f.name == "publisher_credibility")
        self.assertEqual(pub.status, "unavailable")
        self.assertEqual(pub.weight, 0.0)

    def test_risk_level_classification_boundaries(self) -> None:
        self.assertEqual(classify_risk_level(None, 0.0), "Insufficient Data")
        self.assertEqual(classify_risk_level(0.0, 0.3999), "Insufficient Data")
        self.assertEqual(classify_risk_level(0.0, 0.40), "Low")
        self.assertEqual(classify_risk_level(24.99, 0.65), "Low")
        self.assertEqual(classify_risk_level(25.0, 0.65), "Moderate")
        self.assertEqual(classify_risk_level(49.99, 0.65), "Moderate")
        self.assertEqual(classify_risk_level(50.0, 0.80), "High")
        self.assertEqual(classify_risk_level(74.99, 0.80), "High")
        self.assertEqual(classify_risk_level(75.0, 1.0), "Critical")
        self.assertEqual(classify_risk_level(100.0, 1.0), "Critical")

    def test_aggregate_zero_evaluable_indicators_returns_none_score(self) -> None:
        unavailable = [
            RiskFactorResult(
                name=name,
                label=name,
                status="unavailable",
                score=None,
                weight=weight,
                effective_weight=0.0,
                weighted_contribution=None,
                evidence={},
                reason="Unavailable",
                unavailable_reason="Missing inputs",
            )
            for name, weight in INDICATOR_WEIGHTS.items()
        ]
        res = aggregate_risk_factors(article_id=1, scorable_factors=unavailable)
        self.assertIsNone(res.risk_score)
        self.assertEqual(res.coverage_ratio, 0.0)
        self.assertFalse(res.is_sufficient_coverage)
        self.assertEqual(res.risk_level, "Insufficient Data")
        self.assertEqual(res.indicators_evaluated, 0)

    def test_full_assessment_is_deterministic_and_handles_invalid_article_id(self) -> None:
        article_id = self._insert_article(
            company_id=8,
            headline="Sun Pharma receives regulatory clearance",
            content="Approval covers domestic manufacturing unit compliance.",
            publisher="Economic Times",
            article_url="https://example.com/sunpharma-1",
            published_at="2026-12-16T06:00:00Z",
        )
        self._insert_sentiment(
            article_id=article_id,
            positive=0.60,
            negative=0.10,
            neutral=0.30,
            predicted="positive",
        )
        self._insert_stock_bar(company_id=8, recorded_at="2026-12-15", close_price=1500.0)
        self._insert_stock_bar(company_id=8, recorded_at="2026-12-16", close_price=1530.0)

        first = assess_article_risk(article_id, db_path=self.db_path)
        second = assess_article_risk(article_id, db_path=self.db_path)

        self.assertEqual(first.risk_score, second.risk_score)
        self.assertEqual(first.risk_level, second.risk_level)
        self.assertEqual(first.coverage_ratio, second.coverage_ratio)
        self.assertEqual(first.risk_factors, second.risk_factors)
        self.assertTrue(first.is_sufficient_coverage)
        self.assertEqual(first.risk_level, "Low")

        with self.assertRaises(LookupError):
            assess_article_risk(999999, db_path=self.db_path)
        with self.assertRaises(ValueError):
            assess_article_risk(0, db_path=self.db_path)
        with self.assertRaises(ValueError):
            assess_article_risk(True, db_path=self.db_path)  # type: ignore[arg-type]
