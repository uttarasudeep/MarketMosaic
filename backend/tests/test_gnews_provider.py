"""Isolated unit tests for the MarketMosaic GNews v4 provider client.

All HTTP interactions are mocked using `httpx.MockTransport` so no external
network calls or live GNews API keys are required.
"""

from __future__ import annotations

from pathlib import Path
import sys
import unittest
from unittest.mock import patch

import httpx

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.config import Settings  # noqa: E402
from app.services.gnews_provider import (  # noqa: E402
    GNewsArticle,
    GNewsAuthenticationError,
    GNewsConfigurationError,
    GNewsProviderClient,
    GNewsRateLimitError,
    GNewsRequestError,
    GNewsResponseError,
    GNewsSearchParams,
    parse_gnews_search_response,
)

TEST_DUMMY_KEY = "unit-test-dummy-token-000000000000"


def _make_mock_client(handler) -> httpx.Client:
    """Create an httpx.Client backed by an in-memory MockTransport."""
    return httpx.Client(transport=httpx.MockTransport(handler))


class GNewsProviderTests(unittest.TestCase):
    """Unit tests covering GNews request building, parsing, and error handling."""

    def test_successful_search_response_parsing(self) -> None:
        captured: dict[str, object] = {}

        def handler(request: httpx.Request) -> httpx.Response:
            captured["method"] = request.method
            captured["url"] = str(request.url)
            captured["headers"] = dict(request.headers)
            return httpx.Response(
                200,
                json={
                    "totalArticles": 2,
                    "articles": [
                        {
                            "title": "HDFC Bank posts steady quarterly deposit growth",
                            "description": "Quarterly deposit update from Mumbai.",
                            "content": "HDFC Bank reported steady growth... [1200 chars]",
                            "url": "https://example.com/hdfc-deposits",
                            "image": "https://example.com/hdfc.jpg",
                            "publishedAt": "2026-12-17T08:30:00Z",
                            "source": {
                                "name": "Example Financial",
                                "url": "https://example.com",
                            },
                        }
                    ],
                },
            )

        with _make_mock_client(handler) as mock_http:
            client = GNewsProviderClient(api_key=TEST_DUMMY_KEY, http_client=mock_http)
            result = client.search_articles(
                GNewsSearchParams(
                    q='"HDFC Bank"',
                    lang="en",
                    country="in",
                    max_results=10,
                    sortby="publishedAt",
                )
            )

        self.assertEqual(captured["method"], "GET")
        self.assertNotIn(TEST_DUMMY_KEY, str(captured["url"]))
        headers = captured["headers"]
        assert isinstance(headers, dict)
        self.assertEqual(headers.get("x-api-key"), TEST_DUMMY_KEY)

        self.assertEqual(result.query, '"HDFC Bank"')
        self.assertEqual(result.total_articles, 2)
        self.assertEqual(len(result.articles), 1)
        article = result.articles[0]
        self.assertIsInstance(article, GNewsArticle)
        self.assertEqual(article.title, "HDFC Bank posts steady quarterly deposit growth")
        self.assertEqual(article.description, "Quarterly deposit update from Mumbai.")
        self.assertEqual(article.content, "HDFC Bank reported steady growth... [1200 chars]")
        self.assertEqual(article.url, "https://example.com/hdfc-deposits")
        self.assertEqual(article.image_url, "https://example.com/hdfc.jpg")
        self.assertEqual(article.published_at, "2026-12-17T08:30:00Z")
        self.assertEqual(article.source_name, "Example Financial")
        self.assertEqual(article.source_url, "https://example.com")

    def test_empty_articles_response_returns_empty_tuple(self) -> None:
        def handler(_: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json={"totalArticles": 0, "articles": []})

        with _make_mock_client(handler) as mock_http:
            client = GNewsProviderClient(api_key=TEST_DUMMY_KEY, http_client=mock_http)
            result = client.search_articles(GNewsSearchParams(q="TCS"))

        self.assertEqual(result.total_articles, 0)
        self.assertEqual(result.articles, ())

    def test_missing_optional_metadata_defaults_to_none(self) -> None:
        def handler(_: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                json={
                    "totalArticles": 1,
                    "articles": [
                        {
                            "title": "Infosys announces board meeting date",
                            "url": "https://example.com/infy-board",
                            "description": "   ",
                            "content": None,
                            "source": {},
                        }
                    ],
                },
            )

        with _make_mock_client(handler) as mock_http:
            client = GNewsProviderClient(api_key=TEST_DUMMY_KEY, http_client=mock_http)
            result = client.search_articles(GNewsSearchParams(q="Infosys"))

        self.assertEqual(len(result.articles), 1)
        article = result.articles[0]
        self.assertEqual(article.title, "Infosys announces board meeting date")
        self.assertEqual(article.url, "https://example.com/infy-board")
        self.assertIsNone(article.description)
        self.assertIsNone(article.content)
        self.assertIsNone(article.image_url)
        self.assertIsNone(article.published_at)
        self.assertIsNone(article.source_name)
        self.assertIsNone(article.source_url)

    def test_invalid_json_raises_response_error(self) -> None:
        def handler(_: httpx.Request) -> httpx.Response:
            return httpx.Response(200, content=b"<html>not-json</html>")

        with _make_mock_client(handler) as mock_http:
            client = GNewsProviderClient(api_key=TEST_DUMMY_KEY, http_client=mock_http)
            with self.assertRaises(GNewsResponseError) as ctx:
                client.search_articles(GNewsSearchParams(q="RELIANCE"))

        self.assertIn("invalid JSON", str(ctx.exception))
        self.assertNotIn(TEST_DUMMY_KEY, str(ctx.exception))

    def test_unexpected_json_structure_raises_response_error(self) -> None:
        with self.assertRaises(GNewsResponseError):
            parse_gnews_search_response(["not", "an", "object"])
        with self.assertRaises(GNewsResponseError):
            parse_gnews_search_response({"totalArticles": 1})
        with self.assertRaises(GNewsResponseError):
            parse_gnews_search_response({"articles": [{"title": "Missing URL"}]})

    def test_http_401_raises_authentication_error(self) -> None:
        def handler(_: httpx.Request) -> httpx.Response:
            return httpx.Response(
                401,
                json={"errors": ["Your API key is invalid or inactive."]},
            )

        with _make_mock_client(handler) as mock_http:
            client = GNewsProviderClient(api_key=TEST_DUMMY_KEY, http_client=mock_http)
            with self.assertRaises(GNewsAuthenticationError) as ctx:
                client.search_articles(GNewsSearchParams(q="ICICI Bank"))

        self.assertEqual(ctx.exception.status_code, 401)
        self.assertIn("401", str(ctx.exception))
        self.assertNotIn(TEST_DUMMY_KEY, str(ctx.exception))

    def test_http_403_raises_authentication_error(self) -> None:
        def handler(_: httpx.Request) -> httpx.Response:
            return httpx.Response(
                403,
                json={"errors": ["Daily request limit reached or email unverified."]},
            )

        with _make_mock_client(handler) as mock_http:
            client = GNewsProviderClient(api_key=TEST_DUMMY_KEY, http_client=mock_http)
            with self.assertRaises(GNewsAuthenticationError) as ctx:
                client.search_articles(GNewsSearchParams(q="ITC"))

        self.assertEqual(ctx.exception.status_code, 403)
        self.assertIn("403", str(ctx.exception))
        self.assertNotIn(TEST_DUMMY_KEY, str(ctx.exception))

    def test_http_429_raises_rate_limit_error(self) -> None:
        def handler(_: httpx.Request) -> httpx.Response:
            return httpx.Response(
                429,
                json={"errors": ["Too many requests per second."]},
            )

        with _make_mock_client(handler) as mock_http:
            client = GNewsProviderClient(api_key=TEST_DUMMY_KEY, http_client=mock_http)
            with self.assertRaises(GNewsRateLimitError) as ctx:
                client.search_articles(GNewsSearchParams(q="Tata Motors"))

        self.assertEqual(ctx.exception.status_code, 429)
        self.assertIn("429", str(ctx.exception))

    def test_timeout_raises_request_error(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            raise httpx.ReadTimeout("Simulated read timeout", request=request)

        with _make_mock_client(handler) as mock_http:
            client = GNewsProviderClient(
                api_key=TEST_DUMMY_KEY,
                timeout=3.0,
                http_client=mock_http,
            )
            with self.assertRaises(GNewsRequestError) as ctx:
                client.search_articles(GNewsSearchParams(q="Sun Pharma"))

        self.assertIn("timed out", str(ctx.exception))
        self.assertNotIn(TEST_DUMMY_KEY, str(ctx.exception))

    def test_missing_api_key_raises_configuration_error(self) -> None:
        with patch.dict("os.environ", {}, clear=True):
            client = GNewsProviderClient()
            with self.assertRaises(GNewsConfigurationError):
                client.search_articles(GNewsSearchParams(q="HDFCBANK"))

        blank_client = GNewsProviderClient(api_key="   ")
        with self.assertRaises(GNewsConfigurationError):
            blank_client.search_articles(GNewsSearchParams(q="HDFCBANK"))

    def test_settings_hides_gnews_api_key_from_repr_and_dump(self) -> None:
        with patch.dict("os.environ", {"GNEWS_API_KEY": TEST_DUMMY_KEY}, clear=False):
            loaded = Settings()
            self.assertEqual(loaded.gnews_api_key, TEST_DUMMY_KEY)
            self.assertNotIn(TEST_DUMMY_KEY, repr(loaded))
            self.assertNotIn("gnews_api_key", loaded.model_dump())

    def test_search_params_validation(self) -> None:
        with self.assertRaises(ValueError):
            GNewsSearchParams(q="   ")
        with self.assertRaises(ValueError):
            GNewsSearchParams(q="A" * 201)
        with self.assertRaises(ValueError):
            GNewsSearchParams(q="TCS", max_results=0)
        with self.assertRaises(ValueError):
            GNewsSearchParams(q="TCS", sortby="invalid")
