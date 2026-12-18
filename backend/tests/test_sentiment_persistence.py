"""Unit tests for raw sqlite3 sentiment persistence and history queries."""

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
from app.services.sentiment_analysis import SentimentResult  # noqa: E402
from app.services.sentiment_persistence import (  # noqa: E402
    JoinedSentimentRecord,
    PersistedSentimentResult,
    SentimentQueryResult,
    get_sentiment_history,
    persist_sentiment_result,
    query_sentiment_results,
)


def _sample_sentiment(
    *,
    positive: float = 0.85,
    negative: float = 0.05,
    neutral: float = 0.10,
    predicted: str = "positive",
    model_name: str = "ProsusAI/finbert",
) -> SentimentResult:
    return SentimentResult(
        positive_score=positive,
        negative_score=negative,
        neutral_score=neutral,
        predicted_sentiment=predicted,
        model_name=model_name,
    )


class SentimentPersistenceTests(unittest.TestCase):
    """Tests for SQLite sentiment persistence, history ordering, queries, and rollback."""

    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "test_sentiment.db"
        init_db(self.db_path)

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def _insert_article(
        self,
        *,
        symbol: str | None = "TCS",
        headline: str = "TCS reports steady quarterly revenue",
        article_url: str = "https://example.com/tcs-1",
    ) -> int:
        conn = get_connection(self.db_path)
        try:
            company_id: int | None = None
            if symbol is not None:
                row = conn.execute(
                    "SELECT id FROM companies WHERE symbol = ?;", (symbol,)
                ).fetchone()
                self.assertIsNotNone(row)
                company_id = int(row["id"])

            cur = conn.execute(
                "INSERT INTO news_articles (company_id, headline, article_url) "
                "VALUES (?, ?, ?);",
                (company_id, headline, article_url),
            )
            conn.commit()
            return int(cur.lastrowid)
        finally:
            conn.close()

    def test_persist_sentiment_result_stores_all_fields_and_returns_record(self) -> None:
        article_id = self._insert_article()
        sentiment = _sample_sentiment(
            positive=0.8125,
            negative=0.0625,
            neutral=0.125,
            predicted="positive",
            model_name="ProsusAI/finbert",
        )

        persisted = persist_sentiment_result(
            article_id=article_id,
            result=sentiment,
            db_path=self.db_path,
        )

        self.assertIsInstance(persisted, PersistedSentimentResult)
        self.assertGreater(persisted.id, 0)
        self.assertEqual(persisted.article_id, article_id)
        self.assertAlmostEqual(persisted.positive_score, 0.8125)
        self.assertAlmostEqual(persisted.negative_score, 0.0625)
        self.assertAlmostEqual(persisted.neutral_score, 0.125)
        self.assertEqual(persisted.predicted_sentiment, "positive")
        self.assertEqual(persisted.model_name, "ProsusAI/finbert")
        self.assertTrue(persisted.analysed_at)

    def test_repeated_analysis_preserves_separate_historical_records(self) -> None:
        article_id = self._insert_article()
        first = persist_sentiment_result(
            article_id,
            _sample_sentiment(
                positive=0.70, negative=0.10, neutral=0.20, predicted="positive"
            ),
            db_path=self.db_path,
        )
        second = persist_sentiment_result(
            article_id,
            _sample_sentiment(
                positive=0.15, negative=0.65, neutral=0.20, predicted="negative"
            ),
            db_path=self.db_path,
        )

        self.assertNotEqual(first.id, second.id)
        history = get_sentiment_history(article_id, db_path=self.db_path)
        self.assertEqual(len(history), 2)
        self.assertEqual({item.id for item in history}, {first.id, second.id})

    def test_history_ordering_newest_first_with_identical_timestamps(self) -> None:
        article_id = self._insert_article()
        first = persist_sentiment_result(
            article_id,
            _sample_sentiment(predicted="neutral", positive=0.2, negative=0.2, neutral=0.6),
            db_path=self.db_path,
        )
        second = persist_sentiment_result(
            article_id,
            _sample_sentiment(predicted="positive", positive=0.8, negative=0.1, neutral=0.1),
            db_path=self.db_path,
        )

        # Force identical analysed_at timestamps to verify id DESC tie-breaking.
        conn = get_connection(self.db_path)
        try:
            conn.execute(
                "UPDATE sentiment_results SET analysed_at = ? WHERE article_id = ?;",
                ("2026-12-18 12:00:00", article_id),
            )
            conn.commit()
        finally:
            conn.close()

        history = get_sentiment_history(article_id, db_path=self.db_path)
        self.assertEqual(len(history), 2)
        self.assertEqual(history[0].id, second.id)
        self.assertEqual(history[1].id, first.id)
        self.assertEqual(history[0].predicted_sentiment, "positive")
        self.assertEqual(history[1].predicted_sentiment, "neutral")

    def test_nonexistent_article_id_raises_lookup_error(self) -> None:
        with self.assertRaises(LookupError):
            persist_sentiment_result(999999, _sample_sentiment(), db_path=self.db_path)

        with self.assertRaises(LookupError):
            get_sentiment_history(999999, db_path=self.db_path)

    def test_invalid_article_ids_raise_value_error(self) -> None:
        for bad_id in (0, -1, True, False, "1"):
            with self.assertRaises(ValueError):
                persist_sentiment_result(
                    bad_id,  # type: ignore[arg-type]
                    _sample_sentiment(),
                    db_path=self.db_path,
                )
            with self.assertRaises(ValueError):
                get_sentiment_history(
                    bad_id,  # type: ignore[arg-type]
                    db_path=self.db_path,
                )

    def test_invalid_result_object_raises_value_error(self) -> None:
        article_id = self._insert_article()
        for bad_result in (None, "positive", {"predicted_sentiment": "positive"}):
            with self.assertRaises(ValueError):
                persist_sentiment_result(
                    article_id,
                    bad_result,  # type: ignore[arg-type]
                    db_path=self.db_path,
                )

    def test_query_sentiment_results_and_case_insensitive_symbol_filter(self) -> None:
        tcs_id = self._insert_article(
            symbol="TCS",
            headline="TCS wins multi-year banking deal",
            article_url="https://example.com/tcs-deal",
        )
        infy_id = self._insert_article(
            symbol="INFY",
            headline="Infosys updates annual guidance",
            article_url="https://example.com/infy-guidance",
        )
        unlinked_id = self._insert_article(
            symbol=None,
            headline="RBI holds benchmark repo rate",
            article_url="https://example.com/rbi-rate",
        )

        persist_sentiment_result(tcs_id, _sample_sentiment(predicted="positive"), db_path=self.db_path)
        persist_sentiment_result(infy_id, _sample_sentiment(predicted="neutral"), db_path=self.db_path)
        persist_sentiment_result(unlinked_id, _sample_sentiment(predicted="neutral"), db_path=self.db_path)

        all_res = query_sentiment_results(db_path=self.db_path)
        self.assertIsInstance(all_res, SentimentQueryResult)
        self.assertEqual(all_res.total, 3)
        self.assertEqual(len(all_res.items), 3)
        self.assertIsInstance(all_res.items[0], JoinedSentimentRecord)

        # Case-insensitive ticker filter
        tcs_res = query_sentiment_results(db_path=self.db_path, symbol="tcs")
        self.assertEqual(tcs_res.total, 1)
        self.assertEqual(len(tcs_res.items), 1)
        self.assertEqual(tcs_res.items[0].company_symbol, "TCS")
        self.assertEqual(tcs_res.items[0].company_name, "TCS")
        self.assertEqual(tcs_res.items[0].headline, "TCS wins multi-year banking deal")

    def test_pagination_total_count_and_empty_results(self) -> None:
        empty = query_sentiment_results(db_path=self.db_path)
        self.assertEqual(empty.total, 0)
        self.assertEqual(empty.items, ())

        article_id = self._insert_article(symbol="HDFCBANK", article_url="https://example.com/hdfc")
        r1 = persist_sentiment_result(article_id, _sample_sentiment(predicted="positive"), db_path=self.db_path)
        r2 = persist_sentiment_result(article_id, _sample_sentiment(predicted="neutral"), db_path=self.db_path)
        r3 = persist_sentiment_result(article_id, _sample_sentiment(predicted="negative"), db_path=self.db_path)

        # Ensure deterministic ordering for pagination check
        conn = get_connection(self.db_path)
        try:
            conn.execute(
                "UPDATE sentiment_results SET analysed_at = ?;",
                ("2026-12-18 12:00:00",),
            )
            conn.commit()
        finally:
            conn.close()

        page1 = query_sentiment_results(db_path=self.db_path, limit=2, offset=0)
        self.assertEqual(page1.total, 3)
        self.assertEqual([item.id for item in page1.items], [r3.id, r2.id])

        page2 = query_sentiment_results(db_path=self.db_path, limit=2, offset=2)
        self.assertEqual(page2.total, 3)
        self.assertEqual([item.id for item in page2.items], [r1.id])

        no_match = query_sentiment_results(db_path=self.db_path, symbol="NONEXISTENT")
        self.assertEqual(no_match.total, 0)
        self.assertEqual(no_match.items, ())

    def test_invalid_limit_and_offset_raise_value_error(self) -> None:
        for bad_limit in (0, -10, True, False):
            with self.assertRaises(ValueError):
                query_sentiment_results(db_path=self.db_path, limit=bad_limit)  # type: ignore[arg-type]

        for bad_offset in (-1, True, False):
            with self.assertRaises(ValueError):
                query_sentiment_results(db_path=self.db_path, offset=bad_offset)  # type: ignore[arg-type]

    def test_database_rollback_and_connection_cleanup_on_failure(self) -> None:
        article_id = self._insert_article()
        real_conn = get_connection(self.db_path)
        tracked = {"rolled_back": False, "closed": False}

        class FailingInsertCursor:
            def __init__(self, inner: sqlite3.Cursor) -> None:
                self._inner = inner

            def execute(self, sql: str, params=()):
                if "INSERT INTO sentiment_results" in sql:
                    raise sqlite3.OperationalError("Simulated insert failure")
                return self._inner.execute(sql, params)

            def __getattr__(self, name: str):
                return getattr(self._inner, name)

        class TrackingConnection:
            def __init__(self, inner: sqlite3.Connection) -> None:
                self._inner = inner

            def cursor(self):
                return FailingInsertCursor(self._inner.cursor())

            def rollback(self):
                tracked["rolled_back"] = True
                return self._inner.rollback()

            def close(self):
                tracked["closed"] = True
                return self._inner.close()

            def __getattr__(self, name: str):
                return getattr(self._inner, name)

        with patch(
            "app.services.sentiment_persistence.get_connection",
            return_value=TrackingConnection(real_conn),
        ):
            with self.assertRaises(sqlite3.OperationalError):
                persist_sentiment_result(
                    article_id,
                    _sample_sentiment(),
                    db_path=self.db_path,
                )

        self.assertTrue(tracked["rolled_back"])
        self.assertTrue(tracked["closed"])

        # Verify via a fresh connection that no sentiment row was persisted.
        verify_conn = get_connection(self.db_path)
        try:
            count = verify_conn.execute(
                "SELECT COUNT(*) FROM sentiment_results WHERE article_id = ?;",
                (article_id,),
            ).fetchone()[0]
            self.assertEqual(count, 0)
        finally:
            verify_conn.close()

        # Also verify connection cleanup when query_sentiment_results fails.
        query_conn = get_connection(self.db_path)
        query_closed = {"closed": False}

        class FailingQueryCursor:
            def __init__(self, inner: sqlite3.Cursor) -> None:
                self._inner = inner

            def execute(self, sql: str, params=()):
                raise sqlite3.OperationalError("Simulated query failure")

            def __getattr__(self, name: str):
                return getattr(self._inner, name)

        class FailingQueryConnection:
            def __init__(self, inner: sqlite3.Connection) -> None:
                self._inner = inner

            def cursor(self):
                return FailingQueryCursor(self._inner.cursor())

            def close(self):
                query_closed["closed"] = True
                return self._inner.close()

            def __getattr__(self, name: str):
                return getattr(self._inner, name)

        with patch(
            "app.services.sentiment_persistence.get_connection",
            return_value=FailingQueryConnection(query_conn),
        ):
            with self.assertRaises(sqlite3.OperationalError):
                query_sentiment_results(db_path=self.db_path)

        self.assertTrue(query_closed["closed"])

    def test_invalid_sentiment_result_values_are_rejected_without_db_insert(
        self,
    ) -> None:
        article_id = self._insert_article(article_url="https://example.com/invalid-vals")

        invalid_cases = [
            ("NaN score", _sample_sentiment(positive=float("nan"), negative=0.5, neutral=0.5)),
            ("Positive infinity", _sample_sentiment(positive=float("inf"), negative=0.0, neutral=0.0)),
            ("Negative infinity", _sample_sentiment(negative=float("-inf"), positive=0.5, neutral=0.5)),
            ("Score > 1", _sample_sentiment(positive=1.5, negative=-0.2, neutral=0.0)),
            ("Score < 0", _sample_sentiment(positive=-0.1, negative=0.6, neutral=0.5)),
            ("Scores do not sum to 1", _sample_sentiment(positive=0.5, negative=0.5, neutral=0.5)),
            ("Unsupported label", _sample_sentiment(positive=0.4, negative=0.3, neutral=0.3, predicted="bullish")),
            ("Blank model_name", _sample_sentiment(model_name="   ")),
        ]

        with patch(
            "app.services.sentiment_persistence.get_connection",
            wraps=get_connection,
        ) as mock_get_conn:
            for case_name, bad_result in invalid_cases:
                with self.subTest(case=case_name):
                    with self.assertRaises(ValueError):
                        persist_sentiment_result(
                            article_id, bad_result, db_path=self.db_path
                        )
            mock_get_conn.assert_not_called()

        # Verify no database records were created for any invalid result.
        verify_conn = get_connection(self.db_path)
        try:
            count = verify_conn.execute(
                "SELECT COUNT(*) FROM sentiment_results WHERE article_id = ?;",
                (article_id,),
            ).fetchone()[0]
            self.assertEqual(count, 0)
        finally:
            verify_conn.close()


if __name__ == "__main__":
    unittest.main()
