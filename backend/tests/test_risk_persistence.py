"""Unit tests for raw sqlite3 persistence and queries in `risk_persistence.py`."""

from __future__ import annotations

from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.database import get_connection, init_db  # noqa: E402
from app.services.misinformation_risk import (  # noqa: E402
    METHODOLOGY_NOTE,
    RiskAssessmentResult,
    RiskFactorResult,
)
from app.services.risk_persistence import (  # noqa: E402
    PersistedRiskAssessment,
    get_risk_history,
    persist_risk_assessment,
    query_risk_assessments,
)


def _sample_factor(
    *,
    name: str = "extreme_sentiment",
    status: str = "normal",
    score: float | None = 15.0,
    weight: float = 0.25,
    effective_weight: float = 0.3846,
    weighted_contribution: float | None = 5.77,
    unavailable_reason: str | None = None,
) -> RiskFactorResult:
    return RiskFactorResult(
        name=name,
        label=name.replace("_", " ").title(),
        status=status,
        score=score,
        weight=weight,
        effective_weight=effective_weight,
        weighted_contribution=weighted_contribution,
        evidence={"sample_metric": 1.25},
        reason="Test factor reason.",
        unavailable_reason=unavailable_reason,
    )


def _sample_assessment(
    *,
    article_id: int,
    risk_score: float | None = 22.5,
    risk_level: str = "Low",
    coverage_ratio: float = 0.65,
    is_sufficient_coverage: bool = True,
    assessed_at: str = "2026-12-19 08:00:00",
    factors: tuple[RiskFactorResult, ...] | None = None,
) -> RiskAssessmentResult:
    resolved_factors = factors or (
        _sample_factor(name="extreme_sentiment", status="normal", score=15.0),
        _sample_factor(
            name="sentiment_price_divergence",
            status="unavailable",
            score=None,
            weight=0.35,
            effective_weight=0.0,
            weighted_contribution=None,
            unavailable_reason="No aligned stock_data found.",
        ),
    )
    evaluated_names = tuple(
        f.name for f in resolved_factors if f.status in {"normal", "suspicious"}
    )
    unavailable_count = sum(1 for f in resolved_factors if f.status == "unavailable")
    return RiskAssessmentResult(
        article_id=article_id,
        risk_score=risk_score,
        risk_level=risk_level,
        coverage_ratio=coverage_ratio,
        min_coverage_threshold=0.40,
        is_sufficient_coverage=is_sufficient_coverage,
        indicators_evaluated=len(evaluated_names),
        indicators_unavailable=unavailable_count,
        evaluated_indicator_names=evaluated_names,
        risk_factors=resolved_factors,
        explanation=f"Assessed score {risk_score} ({risk_level}).",
        methodology_note=METHODOLOGY_NOTE,
        assessed_at=assessed_at,
    )


class RiskPersistenceTests(unittest.TestCase):
    """Tests covering insertion, JSON round-trip, NULL scores, history, filtering, and rollback."""

    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "test_risk_persistence.db"
        init_db(self.db_path)

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def _insert_article(
        self,
        *,
        company_id: int | None = 1,
        headline: str = "HDFC Bank posts steady quarterly update",
        article_url: str = "https://example.com/hdfc-1",
        publisher: str | None = "Mint",
        published_at: str | None = "2026-12-18T06:00:00Z",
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
                    "Article snippet.",
                    publisher,
                    article_url,
                    published_at,
                    "2026-12-18T08:00:00Z",
                ),
            )
            conn.commit()
            return int(cur.lastrowid)
        finally:
            conn.close()

    def test_successful_insertion_and_json_round_trip(self) -> None:
        article_id = self._insert_article()
        assessment = _sample_assessment(article_id=article_id, risk_score=34.75, risk_level="Moderate")

        persisted = persist_risk_assessment(assessment, db_path=self.db_path)

        self.assertIsInstance(persisted, PersistedRiskAssessment)
        self.assertGreater(persisted.id, 0)
        self.assertEqual(persisted.article_id, article_id)
        self.assertEqual(persisted.risk_score, 34.75)
        self.assertEqual(persisted.risk_level, "Moderate")
        self.assertEqual(persisted.coverage_ratio, 0.65)
        self.assertEqual(persisted.min_coverage_threshold, 0.40)
        self.assertTrue(persisted.is_sufficient_coverage)
        self.assertEqual(persisted.indicators_evaluated, 1)
        self.assertEqual(persisted.indicators_unavailable, 1)
        self.assertEqual(persisted.evaluated_indicator_names, ("extreme_sentiment",))
        self.assertEqual(len(persisted.risk_factors), 2)
        self.assertEqual(persisted.risk_factors[0].weighted_contribution, 5.77)
        self.assertEqual(persisted.risk_factors[0].evidence, {"sample_metric": 1.25})
        self.assertEqual(
            persisted.risk_factors[1].unavailable_reason,
            "No aligned stock_data found.",
        )

    def test_null_risk_score_persists_as_sql_null(self) -> None:
        article_id = self._insert_article()
        assessment = _sample_assessment(
            article_id=article_id,
            risk_score=None,
            risk_level="Insufficient Data",
            coverage_ratio=0.0,
            is_sufficient_coverage=False,
            factors=(
                _sample_factor(
                    name="extreme_sentiment",
                    status="unavailable",
                    score=None,
                    weight=0.25,
                    effective_weight=0.0,
                    weighted_contribution=None,
                    unavailable_reason="Missing sentiment",
                ),
            ),
        )

        persisted = persist_risk_assessment(assessment, db_path=self.db_path)
        self.assertIsNone(persisted.risk_score)
        self.assertEqual(persisted.risk_level, "Insufficient Data")
        self.assertFalse(persisted.is_sufficient_coverage)

        conn = get_connection(self.db_path)
        try:
            row = conn.execute(
                "SELECT risk_score, risk_level FROM risk_assessments WHERE id = ?;",
                (persisted.id,),
            ).fetchone()
            self.assertIsNone(row["risk_score"])
            self.assertEqual(row["risk_level"], "Insufficient Data")
        finally:
            conn.close()

    def test_multiple_assessments_preserve_history_newest_first(self) -> None:
        article_id = self._insert_article()
        first = persist_risk_assessment(
            _sample_assessment(
                article_id=article_id,
                risk_score=12.0,
                risk_level="Low",
                assessed_at="2026-12-18 09:00:00",
            ),
            db_path=self.db_path,
        )
        second = persist_risk_assessment(
            _sample_assessment(
                article_id=article_id,
                risk_score=62.0,
                risk_level="High",
                assessed_at="2026-12-19 09:00:00",
            ),
            db_path=self.db_path,
        )
        # Same timestamp tie-breaker should order higher ID first
        third = persist_risk_assessment(
            _sample_assessment(
                article_id=article_id,
                risk_score=78.0,
                risk_level="Critical",
                assessed_at="2026-12-19 09:00:00",
            ),
            db_path=self.db_path,
        )

        history = get_risk_history(article_id, db_path=self.db_path)
        self.assertEqual([h.id for h in history], [third.id, second.id, first.id])
        self.assertEqual([h.risk_level for h in history], ["Critical", "High", "Low"])

    def test_invalid_and_nonexistent_article_ids(self) -> None:
        with self.assertRaises(LookupError):
            persist_risk_assessment(_sample_assessment(article_id=9999), db_path=self.db_path)
        with self.assertRaises(LookupError):
            get_risk_history(9999, db_path=self.db_path)

        with self.assertRaises(ValueError):
            get_risk_history(0, db_path=self.db_path)
        with self.assertRaises(ValueError):
            get_risk_history(True, db_path=self.db_path)  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            persist_risk_assessment("not-an-assessment", db_path=self.db_path)  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            persist_risk_assessment(
                _sample_assessment(article_id=1, risk_score=120.0), db_path=self.db_path
            )

    def test_query_filters_search_pagination_and_empty_results(self) -> None:
        empty = query_risk_assessments(db_path=self.db_path)
        self.assertEqual(empty.total, 0)
        self.assertEqual(empty.items, ())

        art_hdfc = self._insert_article(
            company_id=1,
            headline="HDFC Bank deposit mobilization surges",
            article_url="https://example.com/hdfc-a",
        )
        art_tcs = self._insert_article(
            company_id=3,
            headline="TCS cloud modernization deal wins award",
            article_url="https://example.com/tcs-a",
        )
        art_infy = self._insert_article(
            company_id=4,
            headline="Infosys quarterly guidance summary",
            article_url="https://example.com/infy-a",
        )

        persist_risk_assessment(
            _sample_assessment(
                article_id=art_hdfc,
                risk_score=18.0,
                risk_level="Low",
                assessed_at="2026-12-19 07:00:00",
            ),
            db_path=self.db_path,
        )
        persist_risk_assessment(
            _sample_assessment(
                article_id=art_tcs,
                risk_score=58.0,
                risk_level="High",
                assessed_at="2026-12-19 08:00:00",
            ),
            db_path=self.db_path,
        )
        persist_risk_assessment(
            _sample_assessment(
                article_id=art_infy,
                risk_score=None,
                risk_level="Insufficient Data",
                coverage_ratio=0.20,
                is_sufficient_coverage=False,
                assessed_at="2026-12-19 09:00:00",
            ),
            db_path=self.db_path,
        )

        # Symbol filter
        tcs_only = query_risk_assessments(db_path=self.db_path, symbol="tcs")
        self.assertEqual(tcs_only.total, 1)
        self.assertEqual(tcs_only.items[0].company_symbol, "TCS")
        self.assertEqual(tcs_only.items[0].company_name, "TCS")

        # Risk level filter (case-insensitive normalization)
        insuff = query_risk_assessments(db_path=self.db_path, risk_level="insufficient data")
        self.assertEqual(insuff.total, 1)
        self.assertIsNone(insuff.items[0].risk_score)

        # Score range filter excludes NULL risk_score rows
        ranged = query_risk_assessments(db_path=self.db_path, min_score=15.0, max_score=60.0)
        self.assertEqual(ranged.total, 2)
        self.assertEqual({item.company_symbol for item in ranged.items}, {"HDFCBANK", "TCS"})

        # Search query across headline/company
        searched = query_risk_assessments(db_path=self.db_path, q="deposit")
        self.assertEqual(searched.total, 1)
        self.assertEqual(searched.items[0].article_id, art_hdfc)

        # Pagination
        p1 = query_risk_assessments(db_path=self.db_path, limit=2, offset=0)
        p2 = query_risk_assessments(db_path=self.db_path, limit=2, offset=2)
        self.assertEqual(p1.total, 3)
        self.assertEqual(len(p1.items), 2)
        self.assertEqual(len(p2.items), 1)
        self.assertEqual(p1.items[0].company_symbol, "INFY")

        # Invalid query params
        with self.assertRaises(ValueError):
            query_risk_assessments(db_path=self.db_path, min_score=60.0, max_score=20.0)
        with self.assertRaises(ValueError):
            query_risk_assessments(db_path=self.db_path, risk_level="Unknown")
        with self.assertRaises(ValueError):
            query_risk_assessments(db_path=self.db_path, limit=0)

    def test_database_error_rolls_back_and_closes_connection(self) -> None:
        article_id = self._insert_article()
        real_conn = get_connection(self.db_path)

        class FailingInsertConnection:
            def __init__(self, inner: sqlite3.Connection) -> None:
                self._inner = inner
                self.rolled_back = False
                self.closed = False

            def cursor(self):
                inner_cursor = self._inner.cursor()

                class CursorProxy:
                    lastrowid = None

                    def execute(self, sql: str, params=()):
                        if "INSERT INTO risk_assessments" in sql:
                            raise sqlite3.OperationalError("Simulated DB write failure")
                        return inner_cursor.execute(sql, params)

                    def fetchone(self):
                        return inner_cursor.fetchone()

                return CursorProxy()

            def commit(self) -> None:
                self._inner.commit()

            def rollback(self) -> None:
                self.rolled_back = True
                self._inner.rollback()

            def close(self) -> None:
                self.closed = True
                self._inner.close()

        proxy = FailingInsertConnection(real_conn)
        with patch("app.services.risk_persistence.get_connection", return_value=proxy):
            with self.assertRaises(sqlite3.OperationalError):
                persist_risk_assessment(
                    _sample_assessment(article_id=article_id), db_path=self.db_path
                )

        self.assertTrue(proxy.rolled_back)
        self.assertTrue(proxy.closed)
        self.assertEqual(query_risk_assessments(db_path=self.db_path).total, 0)
