"""Unit tests for news preprocessing, cleaning, timestamp normalization, and validation."""

from __future__ import annotations

from pathlib import Path
import sys
import unittest

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.services.news_preprocessing import (  # noqa: E402
    ValidatedNewsArticle,
    preprocess_article,
    preprocess_articles,
)


class NewsPreprocessingTests(unittest.TestCase):
    """Tests covering all preprocessing validation and cleaning rules."""

    def test_valid_article_is_cleaned_and_preserved(self) -> None:
        result = preprocess_article(
            {
                "title": "  HDFC Bank &amp; RBI   issue  <b>update</b> ",
                "url": "https://example.com/news/hdfc-1?utm_source=test",
                "description": " Quarterly   update &amp; summary. ",
                "content": "<p>Detailed snippet   here.</p>",
                "publisher": "  The Economic Times  ",
                "publishedAt": "2026-12-17T09:30:00Z",
            },
            company_id=1,
            company_symbol="hdfcbank",
        )

        self.assertIsInstance(result, ValidatedNewsArticle)
        self.assertEqual(result.company_id, 1)
        self.assertEqual(result.company_symbol, "HDFCBANK")
        self.assertEqual(result.headline, "HDFC Bank & RBI issue update")
        self.assertEqual(
            result.article_url,
            "https://example.com/news/hdfc-1?utm_source=test",
        )
        self.assertEqual(result.description, "Quarterly update & summary.")
        self.assertEqual(result.content, "Detailed snippet here.")
        self.assertEqual(
            result.stored_content,
            "Quarterly update & summary.\n\nDetailed snippet here.",
        )
        self.assertEqual(result.publisher, "The Economic Times")
        self.assertEqual(result.published_at, "2026-12-17T09:30:00Z")

    def test_missing_or_blank_headline_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            preprocess_article({"url": "https://example.com/1"})
        with self.assertRaises(ValueError):
            preprocess_article({"title": "   \n\t  ", "url": "https://example.com/1"})

    def test_invalid_or_unsupported_urls_are_rejected(self) -> None:
        for bad_url in (
            None,
            "",
            "not-a-url",
            "/relative/path",
            "ftp://example.com/news",
            "javascript:alert(1)",
            "https://localhost/no-tld",
            "https://example.com/has space",
        ):
            with self.assertRaises(ValueError):
                preprocess_article({"title": "Valid headline", "url": bad_url})

    def test_missing_optional_metadata_stays_none(self) -> None:
        result = preprocess_article(
            {
                "title": "Infosys Q3 update",
                "url": "http://example.com/infy",
                "description": "   ",
                "content": None,
                "publisher": "",
                "publishedAt": None,
            }
        )

        self.assertIsNone(result.description)
        self.assertIsNone(result.content)
        self.assertIsNone(result.stored_content)
        self.assertIsNone(result.publisher)
        self.assertIsNone(result.published_at)

    def test_valid_timezone_aware_timestamp_normalizes_to_utc(self) -> None:
        # 14:30:00 IST (+05:30) == 09:00:00 UTC
        result = preprocess_article(
            {
                "title": "TCS wins deal",
                "url": "https://example.com/tcs",
                "publishedAt": "2026-12-17T14:30:00+05:30",
            }
        )
        self.assertEqual(result.published_at, "2026-12-17T09:00:00Z")

    def test_invalid_timestamp_is_rejected_not_replaced(self) -> None:
        with self.assertRaises(ValueError):
            preprocess_article(
                {
                    "title": "TCS wins deal",
                    "url": "https://example.com/tcs",
                    "publishedAt": "17-Dec-2026 bad-format",
                }
            )

    def test_whitespace_normalization_across_fields(self) -> None:
        result = preprocess_article(
            {
                "title": "Reliance\n\tIndustries   expands   capacity",
                "url": "https://example.com/ril",
                "description": "Line one\n\n\tLine   two",
                "publisher": "Business\t  Standard ",
            }
        )
        self.assertEqual(result.headline, "Reliance Industries expands capacity")
        self.assertEqual(result.description, "Line one Line two")
        self.assertEqual(result.publisher, "Business Standard")

    def test_mixed_valid_and_malformed_batch_separates_results(self) -> None:
        batch = [
            "malformed-non-dict",
            {"title": "   ", "url": "https://example.com/bad-headline"},
            {"title": "Bad scheme", "url": "ftp://example.com/bad-url"},
            {
                "title": "Valid ITC headline",
                "url": "https://example.com/itc",
                "publishedAt": "2026-12-17T05:00:00Z",
                "publisher": "Mint",
            },
        ]

        summary = preprocess_articles(batch, company_id=7, company_symbol="ITC")

        self.assertEqual(summary.total_received, 4)
        self.assertEqual(summary.valid_count, 1)
        self.assertEqual(summary.rejected_count, 3)
        self.assertEqual(summary.valid_articles[0].headline, "Valid ITC headline")
        self.assertEqual([r.index for r in summary.rejected_articles], [0, 1, 2])
        for rejected in summary.rejected_articles:
            self.assertTrue(bool(rejected.reason))
