"""Integration tests for POST /api/news/ingest and GET /api/news."""

from __future__ import annotations

from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
import httpx

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.database import init_db  # noqa: E402
from app.main import app  # noqa: E402
from app.routes.news import get_database_path, get_gnews_client  # noqa: E402
from app.services.gnews_provider import GNewsProviderClient  # noqa: E402

TEST_DUMMY_KEY = "unit-test-dummy-token-000000000000"


class NewsApiTests(unittest.TestCase):
    """Endpoint tests using TestClient, temporary SQLite, and mocked GNews HTTP."""

    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "news_api_test.db"
        init_db(self.db_path)

        app.dependency_overrides[get_database_path] = lambda: self.db_path
        self.client = TestClient(app)

    def tearDown(self) -> None:
        app.dependency_overrides.clear()
        self.temp_dir.cleanup()

    def test_get_news_returns_empty_list_initially(self) -> None:
        resp = self.client.get("/api/news")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(
            resp.json(),
            {"total": 0, "limit": 20, "offset": 0, "items": []},
        )

    def test_post_ingest_and_get_news_filters_search_and_pagination(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            q = request.url.params.get("q", "")
            if "HDFC" in q:
                articles = [
                    {
                        "title": "HDFC Bank expands rural branch footprint",
                        "description": "Branch network milestone across India.",
                        "url": "https://example.com/hdfc-branch",
                        "publishedAt": "2026-12-17T08:00:00Z",
                        "source": {"name": "Mint"},
                    },
                    {
                        "title": "HDFC Bank Q3 deposit mobilization update",
                        "description": "Steady retail term deposit growth.",
                        "url": "https://example.com/hdfc-deposits",
                        "publishedAt": "2026-12-17T07:00:00Z",
                        "source": {"name": "Economic Times"},
                    },
                ]
            elif "TCS" in q:
                articles = [
                    {
                        "title": "TCS secures European banking cloud contract",
                        "description": "Multi-year modernization engagement.",
                        "url": "https://example.com/tcs-cloud",
                        "publishedAt": "2026-12-17T09:00:00Z",
                        "source": {"name": "Business Standard"},
                    }
                ]
            else:
                articles = []
            return httpx.Response(200, json={"totalArticles": len(articles), "articles": articles})

        with httpx.Client(transport=httpx.MockTransport(handler)) as mock_http:
            provider = GNewsProviderClient(api_key=TEST_DUMMY_KEY, http_client=mock_http)
            app.dependency_overrides[get_gnews_client] = lambda: provider

            with patch("app.services.news_ingestion.time.sleep", return_value=None):
                ingest_resp = self.client.post("/api/news/ingest")

        self.assertEqual(ingest_resp.status_code, 200)
        ingest_data = ingest_resp.json()
        self.assertEqual(ingest_data["companies_queried"], 8)
        self.assertEqual(ingest_data["companies_succeeded"], 8)
        self.assertEqual(ingest_data["total_fetched"], 3)
        self.assertEqual(ingest_data["total_inserted"], 3)
        self.assertEqual(ingest_data["total_duplicates_skipped"], 0)

        # Listing all
        list_resp = self.client.get("/api/news")
        self.assertEqual(list_resp.status_code, 200)
        payload = list_resp.json()
        self.assertEqual(payload["total"], 3)
        self.assertEqual(len(payload["items"]), 3)
        # Most recent published_at first (TCS 09:00Z)
        self.assertEqual(payload["items"][0]["company_symbol"], "TCS")

        # Company filter
        hdfc_resp = self.client.get("/api/news", params={"symbol": "HDFCBANK"})
        self.assertEqual(hdfc_resp.status_code, 200)
        self.assertEqual(hdfc_resp.json()["total"], 2)
        self.assertTrue(
            all(item["company_symbol"] == "HDFCBANK" for item in hdfc_resp.json()["items"])
        )

        # Headline search
        search_resp = self.client.get("/api/news", params={"q": "deposit"})
        self.assertEqual(search_resp.status_code, 200)
        self.assertEqual(search_resp.json()["total"], 1)
        self.assertEqual(
            search_resp.json()["items"][0]["headline"],
            "HDFC Bank Q3 deposit mobilization update",
        )

        # Publisher filter
        pub_resp = self.client.get("/api/news", params={"publisher": "Mint"})
        self.assertEqual(pub_resp.status_code, 200)
        self.assertEqual(pub_resp.json()["total"], 1)

        # Pagination
        page1 = self.client.get("/api/news", params={"limit": 2, "offset": 0}).json()
        page2 = self.client.get("/api/news", params={"limit": 2, "offset": 2}).json()
        self.assertEqual(page1["total"], 3)
        self.assertEqual(len(page1["items"]), 2)
        self.assertEqual(len(page2["items"]), 1)
        self.assertNotEqual(page1["items"][0]["id"], page2["items"][0]["id"])

    def test_invalid_query_parameters_are_rejected(self) -> None:
        self.assertEqual(self.client.get("/api/news", params={"limit": 0}).status_code, 422)
        self.assertEqual(self.client.get("/api/news", params={"limit": 101}).status_code, 422)
        self.assertEqual(self.client.get("/api/news", params={"offset": -1}).status_code, 422)
        self.assertEqual(self.client.get("/api/news", params={"q": "   "}).status_code, 400)

    def test_ingest_unknown_symbol_returns_404(self) -> None:
        provider = GNewsProviderClient(api_key=TEST_DUMMY_KEY)
        app.dependency_overrides[get_gnews_client] = lambda: provider
        resp = self.client.post("/api/news/ingest", json={"symbol": "INVALID"})
        self.assertEqual(resp.status_code, 404)

    def test_ingest_missing_api_key_returns_503_without_leaking_secrets(self) -> None:
        provider = GNewsProviderClient(api_key="")
        app.dependency_overrides[get_gnews_client] = lambda: provider
        resp = self.client.post("/api/news/ingest", json={"symbol": "HDFCBANK"})
        self.assertEqual(resp.status_code, 503)
        self.assertIn("not configured", resp.json()["detail"])

    def test_ingest_rate_limit_returns_429(self) -> None:
        def handler(_: httpx.Request) -> httpx.Response:
            return httpx.Response(429, json={"errors": ["Too many requests."]})

        with httpx.Client(transport=httpx.MockTransport(handler)) as mock_http:
            provider = GNewsProviderClient(api_key=TEST_DUMMY_KEY, http_client=mock_http)
            app.dependency_overrides[get_gnews_client] = lambda: provider
            resp = self.client.post("/api/news/ingest", json={"symbol": "TCS"})

        self.assertEqual(resp.status_code, 429)

    def test_ingest_provider_auth_error_returns_502_without_exposing_key(self) -> None:
        def handler(_: httpx.Request) -> httpx.Response:
            return httpx.Response(401, json={"errors": ["Invalid key."]})

        with httpx.Client(transport=httpx.MockTransport(handler)) as mock_http:
            provider = GNewsProviderClient(api_key=TEST_DUMMY_KEY, http_client=mock_http)
            app.dependency_overrides[get_gnews_client] = lambda: provider
            resp = self.client.post("/api/news/ingest", json={"symbol": "INFY"})

        self.assertEqual(resp.status_code, 502)
        self.assertNotIn(TEST_DUMMY_KEY, resp.text)
