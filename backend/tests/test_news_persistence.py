"""Unit tests for raw sqlite3 news persistence, URL deduplication, and queries."""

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
from app.services.news_persistence import (  # noqa: E402
    load_tracked_companies,
    persist_news_articles,
    query_news_articles,
)
from app.services.news_preprocessing import ValidatedNewsArticle  # noqa: E402


def _article(
    *,
    company_symbol: str | None = "HDFCBANK",
    company_id: int | None = None,
    headline: str = "HDFC Bank posts steady growth",
    stored_content: str | None = "Deposit growth update.",
    publisher: str | None = "Economic Times",
    article_url: str = "https://example.com/hdfc-1",
    published_at: str | None = "2026-12-17T06:00:00Z",
) -> ValidatedNewsArticle:
    return ValidatedNewsArticle(
        company_id=company_id,
        company_symbol=company_symbol,
        headline=headline,
        description=stored_content,
        content=None,
        stored_content=stored_content,
        publisher=publisher,
        article_url=article_url,
        published_at=published_at,
    )


class NewsPersistenceTests(unittest.TestCase):
    """Tests for SQLite insertion, deduplication, metadata preservation, and rollback."""

    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "test_news.db"
        init_db(self.db_path)

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_load_tracked_companies_returns_all_eight_nse_companies(self) -> None:
        companies = load_tracked_companies(self.db_path)
        self.assertEqual(len(companies), 8)
        self.assertEqual(
            {c.symbol for c in companies},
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

    def test_successful_insertion_timestamps_and_company_association(self) -> None:
        collected_ts = "2026-12-17T10:00:00Z"
        published_ts = "2026-12-17T04:15:00Z"
        res = persist_news_articles(
            [
                _article(
                    company_symbol="TCS",
                    headline="TCS expands cloud partnership",
                    article_url="https://example.com/tcs-cloud",
                    published_at=published_ts,
                )
            ],
            db_path=self.db_path,
            collected_at=collected_ts,
        )

        self.assertEqual(res.total_received, 1)
        self.assertEqual(res.inserted_count, 1)
        self.assertEqual(res.duplicates_skipped_count, 0)
        self.assertEqual(res.failed_count, 0)

        queried = query_news_articles(db_path=self.db_path)
        self.assertEqual(queried.total, 1)
        row = queried.items[0]
        self.assertEqual(row.company_symbol, "TCS")
        self.assertEqual(row.company_name, "TCS")
        self.assertEqual(row.published_at, published_ts)
        self.assertEqual(row.collected_at, collected_ts)
        self.assertNotEqual(row.published_at, row.collected_at)

    def test_duplicate_url_within_single_batch_is_skipped(self) -> None:
        shared_url = "https://example.com/banking-sector-rbi"
        res = persist_news_articles(
            [
                _article(
                    company_symbol="HDFCBANK",
                    headline="RBI policy impacts major banks",
                    article_url=shared_url,
                ),
                _article(
                    company_symbol="ICICIBANK",
                    headline="RBI policy impacts major banks",
                    article_url=shared_url,
                ),
            ],
            db_path=self.db_path,
            collected_at="2026-12-17T10:00:00Z",
        )

        self.assertEqual(res.inserted_count, 1)
        self.assertEqual(res.duplicates_skipped_count, 1)
        queried = query_news_articles(db_path=self.db_path)
        self.assertEqual(queried.total, 1)
        # First deterministic match (HDFCBANK) keeps the company association.
        self.assertEqual(queried.items[0].company_symbol, "HDFCBANK")

    def test_repeated_ingestion_preserves_existing_useful_metadata(self) -> None:
        url = "https://example.com/infy-results"
        first = persist_news_articles(
            [
                _article(
                    company_symbol="INFY",
                    headline="Infosys announces quarterly guidance",
                    stored_content="Detailed existing snippet.",
                    publisher="Mint",
                    article_url=url,
                    published_at="2026-12-17T05:00:00Z",
                )
            ],
            db_path=self.db_path,
            collected_at="2026-12-17T08:00:00Z",
        )
        self.assertEqual(first.inserted_count, 1)

        # Second ingestion has null/empty optional fields; must NOT overwrite useful fields.
        second = persist_news_articles(
            [
                _article(
                    company_symbol="TCS",
                    headline="Infosys announces quarterly guidance",
                    stored_content=None,
                    publisher=None,
                    article_url=url,
                    published_at=None,
                )
            ],
            db_path=self.db_path,
            collected_at="2026-12-17T12:00:00Z",
        )

        self.assertEqual(second.inserted_count, 0)
        self.assertEqual(second.duplicates_skipped_count, 1)

        queried = query_news_articles(db_path=self.db_path)
        self.assertEqual(queried.total, 1)
        row = queried.items[0]
        self.assertEqual(row.company_symbol, "INFY")
        self.assertEqual(row.content, "Detailed existing snippet.")
        self.assertEqual(row.publisher, "Mint")
        self.assertEqual(row.published_at, "2026-12-17T05:00:00Z")

    def test_duplicate_backfills_only_missing_optional_fields(self) -> None:
        url = "https://example.com/itc-backfill"
        persist_news_articles(
            [
                _article(
                    company_symbol="ITC",
                    headline="ITC consumer segment update",
                    stored_content=None,
                    publisher=None,
                    article_url=url,
                    published_at=None,
                )
            ],
            db_path=self.db_path,
            collected_at="2026-12-17T08:00:00Z",
        )

        res = persist_news_articles(
            [
                _article(
                    company_symbol="ITC",
                    headline="ITC consumer segment update",
                    stored_content="Newly available snippet.",
                    publisher="Business Standard",
                    article_url=url,
                    published_at="2026-12-17T06:30:00Z",
                )
            ],
            db_path=self.db_path,
            collected_at="2026-12-17T12:00:00Z",
        )

        self.assertEqual(res.duplicates_skipped_count, 1)
        row = query_news_articles(db_path=self.db_path).items[0]
        self.assertEqual(row.content, "Newly available snippet.")
        self.assertEqual(row.publisher, "Business Standard")
        self.assertEqual(row.published_at, "2026-12-17T06:30:00Z")

    def test_unknown_company_symbol_is_counted_as_failed_without_insert(self) -> None:
        res = persist_news_articles(
            [_article(company_symbol="NONEXISTENT", article_url="https://example.com/bad-co")],
            db_path=self.db_path,
        )

        self.assertEqual(res.inserted_count, 0)
        self.assertEqual(res.failed_count, 1)
        self.assertEqual(len(res.failures), 1)
        self.assertEqual(query_news_articles(db_path=self.db_path).total, 0)

    def test_database_error_rolls_back_entire_transaction(self) -> None:
        real_conn = get_connection(self.db_path)

        class FailingAfterFirstInsertConnection:
            def __init__(self, inner: sqlite3.Connection) -> None:
                self._inner = inner
                self.insert_calls = 0
                self.rolled_back = False

            def cursor(self):
                outer = self
                inner_cursor = self._inner.cursor()

                class CursorProxy:
                    def execute(self, sql: str, params=()):
                        if "INSERT INTO news_articles" in sql:
                            outer.insert_calls += 1
                            if outer.insert_calls == 2:
                                raise sqlite3.OperationalError("Simulated disk I/O error")
                        return inner_cursor.execute(sql, params)

                    def fetchall(self):
                        return inner_cursor.fetchall()

                    def fetchone(self):
                        return inner_cursor.fetchone()

                return CursorProxy()

            def commit(self) -> None:
                self._inner.commit()

            def rollback(self) -> None:
                self.rolled_back = True
                self._inner.rollback()

            def close(self) -> None:
                self._inner.close()

        proxy = FailingAfterFirstInsertConnection(real_conn)
        with patch("app.services.news_persistence.get_connection", return_value=proxy):
            with self.assertRaises(sqlite3.OperationalError):
                persist_news_articles(
                    [
                        _article(company_symbol="TCS", article_url="https://example.com/1"),
                        _article(company_symbol="INFY", article_url="https://example.com/2"),
                    ],
                    db_path=self.db_path,
                )

        self.assertTrue(proxy.rolled_back)
        self.assertEqual(query_news_articles(db_path=self.db_path).total, 0)
