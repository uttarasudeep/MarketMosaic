"""Unit tests for controlled multi-company news ingestion orchestration."""

from __future__ import annotations

from pathlib import Path
import sys
import tempfile
import unittest

import httpx

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.database import init_db  # noqa: E402
from app.services.gnews_provider import (  # noqa: E402
    GNewsConfigurationError,
    GNewsProviderClient,
)
from app.services.news_ingestion import (  # noqa: E402
    COMPANY_SEARCH_QUERIES,
    build_company_search_query,
    ingest_company_news,
)
from app.services.news_persistence import (  # noqa: E402
    TrackedCompany,
    load_tracked_companies,
    query_news_articles,
)

TEST_DUMMY_KEY = "unit-test-dummy-token-000000000000"


class NewsIngestionTests(unittest.TestCase):
    """Tests for retrieval, rate-limit pacing, error isolation, and mapping."""

    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "test_ingest.db"
        init_db(self.db_path)

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_all_eight_companies_have_unambiguous_queries_and_ingest_cleanly(self) -> None:
        companies = load_tracked_companies(self.db_path)
        self.assertEqual(len(companies), 8)
        for comp in companies:
            self.assertIn(comp.symbol, COMPANY_SEARCH_QUERIES)
            self.assertLessEqual(len(build_company_search_query(comp)), 200)

        seen_queries: list[str] = []
        sleep_calls: list[float] = []

        def handler(request: httpx.Request) -> httpx.Response:
            q = request.url.params.get("q", "")
            seen_queries.append(q)
            idx = len(seen_queries)
            return httpx.Response(
                200,
                json={
                    "totalArticles": 1,
                    "articles": [
                        {
                            "title": f"Market update {idx}",
                            "description": f"Summary for query {idx}",
                            "url": f"https://example.com/news/{idx}",
                            "publishedAt": "2026-12-17T06:00:00Z",
                            "source": {"name": "Business Standard"},
                        }
                    ],
                },
            )

        with httpx.Client(transport=httpx.MockTransport(handler)) as mock_http:
            provider = GNewsProviderClient(api_key=TEST_DUMMY_KEY, http_client=mock_http)
            summary = ingest_company_news(
                db_path=self.db_path,
                provider_client=provider,
                request_interval_seconds=1.05,
                sleep_fn=sleep_calls.append,
            )

        self.assertEqual(summary.companies_queried, 8)
        self.assertEqual(summary.companies_succeeded, 8)
        self.assertEqual(summary.companies_failed, 0)
        self.assertEqual(summary.total_fetched, 8)
        self.assertEqual(summary.total_valid, 8)
        self.assertEqual(summary.total_inserted, 8)
        self.assertEqual(len(sleep_calls), 7)  # Rate-limit pause between 8 sequential requests

        stored = query_news_articles(db_path=self.db_path, limit=20)
        self.assertEqual(stored.total, 8)
        self.assertEqual(
            {item.company_symbol for item in stored.items},
            {c.symbol for c in companies},
        )

    def test_empty_response_succeeds_with_zero_articles(self) -> None:
        def handler(_: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json={"totalArticles": 0, "articles": []})

        with httpx.Client(transport=httpx.MockTransport(handler)) as mock_http:
            provider = GNewsProviderClient(api_key=TEST_DUMMY_KEY, http_client=mock_http)
            summary = ingest_company_news(
                db_path=self.db_path,
                symbol="HDFCBANK",
                provider_client=provider,
                sleep_fn=lambda _: None,
            )

        self.assertEqual(summary.companies_queried, 1)
        self.assertEqual(summary.companies_succeeded, 1)
        self.assertEqual(summary.total_fetched, 0)
        self.assertEqual(summary.total_inserted, 0)

    def test_authentication_failure_halts_remaining_requests(self) -> None:
        calls = 0

        def handler(_: httpx.Request) -> httpx.Response:
            nonlocal calls
            calls += 1
            return httpx.Response(401, json={"errors": ["Invalid API key."]})

        with httpx.Client(transport=httpx.MockTransport(handler)) as mock_http:
            provider = GNewsProviderClient(api_key=TEST_DUMMY_KEY, http_client=mock_http)
            summary = ingest_company_news(
                db_path=self.db_path,
                provider_client=provider,
                sleep_fn=lambda _: None,
            )

        self.assertEqual(calls, 1)
        self.assertEqual(summary.companies_queried, 1)
        self.assertEqual(summary.companies_failed, 1)
        self.assertEqual(summary.company_results[0].error_type, "authentication")
        self.assertEqual(summary.company_results[1].status, "skipped")

    def test_rate_limit_failure_halts_without_aggressive_retries(self) -> None:
        calls = 0

        def handler(_: httpx.Request) -> httpx.Response:
            nonlocal calls
            calls += 1
            if calls == 1:
                return httpx.Response(
                    200,
                    json={
                        "totalArticles": 1,
                        "articles": [
                            {
                                "title": "HDFC Bank deposit news",
                                "url": "https://example.com/hdfc-ok",
                                "publishedAt": "2026-12-17T06:00:00Z",
                            }
                        ],
                    },
                )
            return httpx.Response(429, json={"errors": ["Rate limit exceeded."]})

        with httpx.Client(transport=httpx.MockTransport(handler)) as mock_http:
            provider = GNewsProviderClient(api_key=TEST_DUMMY_KEY, http_client=mock_http)
            summary = ingest_company_news(
                db_path=self.db_path,
                provider_client=provider,
                sleep_fn=lambda _: None,
            )

        self.assertEqual(calls, 2)
        self.assertEqual(summary.companies_succeeded, 1)
        self.assertEqual(summary.companies_failed, 1)
        self.assertEqual(summary.total_inserted, 1)
        self.assertEqual(summary.company_results[1].error_type, "rate_limit")

    def test_one_company_timeout_allows_remaining_companies_to_succeed(self) -> None:
        calls = 0

        def handler(request: httpx.Request) -> httpx.Response:
            nonlocal calls
            calls += 1
            if calls == 2:
                raise httpx.ReadTimeout("Simulated timeout for second company", request=request)
            return httpx.Response(
                200,
                json={
                    "totalArticles": 1,
                    "articles": [
                        {
                            "title": f"Article {calls}",
                            "url": f"https://example.com/item-{calls}",
                            "publishedAt": "2026-12-17T06:00:00Z",
                        }
                    ],
                },
            )

        with httpx.Client(transport=httpx.MockTransport(handler)) as mock_http:
            provider = GNewsProviderClient(api_key=TEST_DUMMY_KEY, http_client=mock_http)
            summary = ingest_company_news(
                db_path=self.db_path,
                provider_client=provider,
                sleep_fn=lambda _: None,
            )

        self.assertEqual(summary.companies_queried, 8)
        self.assertEqual(summary.companies_succeeded, 7)
        self.assertEqual(summary.companies_failed, 1)
        self.assertEqual(summary.total_inserted, 7)
        self.assertEqual(summary.company_results[1].status, "failed")
        self.assertEqual(summary.company_results[1].error_type, "provider_request")

    def test_missing_api_key_raises_configuration_error(self) -> None:
        provider = GNewsProviderClient(api_key="")
        with self.assertRaises(GNewsConfigurationError):
            ingest_company_news(
                db_path=self.db_path,
                symbol="TCS",
                provider_client=provider,
                sleep_fn=lambda _: None,
            )

    def test_unknown_symbol_raises_lookup_error(self) -> None:
        provider = GNewsProviderClient(api_key=TEST_DUMMY_KEY)
        with self.assertRaises(LookupError):
            ingest_company_news(
                db_path=self.db_path,
                symbol="UNKNOWNCO",
                provider_client=provider,
                sleep_fn=lambda _: None,
            )

    def test_fallback_query_for_non_seeded_company(self) -> None:
        custom = TrackedCompany(
            id=99,
            name="Larsen & Toubro",
            symbol="LT",
            exchange="NSE",
            sector="Construction",
        )
        self.assertEqual(build_company_search_query(custom), '"Larsen & Toubro" OR LT')

    def test_articles_persist_per_company_and_deduplicate_across_companies(self) -> None:
        calls = 0

        def handler(_: httpx.Request) -> httpx.Response:
            nonlocal calls
            calls += 1
            return httpx.Response(
                200,
                json={
                    "totalArticles": 1,
                    "articles": [
                        {
                            "title": f"Shared headline {calls}",
                            "url": "https://example.com/shared-article",
                            "publishedAt": "2026-12-17T06:00:00Z",
                        }
                    ],
                },
            )

        with httpx.Client(transport=httpx.MockTransport(handler)) as mock_http:
            provider = GNewsProviderClient(api_key=TEST_DUMMY_KEY, http_client=mock_http)
            summary = ingest_company_news(
                db_path=self.db_path,
                provider_client=provider,
                max_requests_per_run=2,
                sleep_fn=lambda _: None,
            )

        self.assertEqual(summary.companies_succeeded, 2)
        self.assertEqual(summary.total_fetched, 2)
        self.assertEqual(summary.total_inserted, 1)
        self.assertEqual(summary.total_duplicates_skipped, 1)
        stored = query_news_articles(db_path=self.db_path, limit=20)
        self.assertEqual(stored.total, 1)
