"""Modular GNews API v4 provider client for MarketMosaic.

This module isolates provider-specific HTTP communication and JSON response
parsing from downstream news preprocessing and SQLite persistence.

Official reference: https://docs.gnews.io/
"""

from __future__ import annotations

from dataclasses import dataclass
import os
from typing import Any

import httpx

import app.config  # Ensures `.env` is loaded via python-dotenv on import.

GNEWS_API_BASE_URL: str = "https://gnews.io/api/v4"
GNEWS_SEARCH_ENDPOINT: str = "/search"
DEFAULT_TIMEOUT_SECONDS: float = 10.0
MAX_QUERY_LENGTH: int = 200
MIN_MAX_RESULTS: int = 1
MAX_RESULTS_LIMIT: int = 100
DEFAULT_FREE_TIER_MAX_RESULTS: int = 10
VALID_SORT_ORDERS: frozenset[str] = frozenset({"publishedAt", "relevance"})


class GNewsProviderError(RuntimeError):
    """Base exception for GNews provider configuration, transport, and API errors."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class GNewsConfigurationError(GNewsProviderError):
    """Raised when GNEWS_API_KEY is missing or blank."""


class GNewsAuthenticationError(GNewsProviderError):
    """Raised on HTTP 401 (invalid/inactive key) or 403 (unverified/quota exhausted)."""


class GNewsRateLimitError(GNewsProviderError):
    """Raised on HTTP 429 when GNews per-second rate limits are exceeded."""


class GNewsRequestError(GNewsProviderError):
    """Raised on HTTP client timeouts, network failures, or unexpected HTTP errors."""


class GNewsResponseError(GNewsProviderError):
    """Raised when GNews returns invalid JSON or an unexpected response structure."""


@dataclass(frozen=True)
class GNewsSearchParams:
    """Validated query parameters for the GNews v4 `/search` endpoint."""

    q: str
    lang: str | None = "en"
    country: str | None = "in"
    max_results: int = DEFAULT_FREE_TIER_MAX_RESULTS
    in_fields: str | None = None
    from_dt: str | None = None
    to_dt: str | None = None
    sortby: str | None = "publishedAt"
    page: int | None = None

    def __post_init__(self) -> None:
        cleaned_query = self.q.strip() if isinstance(self.q, str) else ""
        if not cleaned_query:
            raise ValueError("Search query 'q' must be a non-empty string.")
        if len(cleaned_query) > MAX_QUERY_LENGTH:
            raise ValueError(
                f"Search query 'q' exceeds GNews maximum length of {MAX_QUERY_LENGTH} characters."
            )
        if not (MIN_MAX_RESULTS <= self.max_results <= MAX_RESULTS_LIMIT):
            raise ValueError(
                f"Parameter 'max_results' must be between {MIN_MAX_RESULTS} and {MAX_RESULTS_LIMIT}."
            )
        if self.sortby is not None and self.sortby not in VALID_SORT_ORDERS:
            allowed = ", ".join(sorted(VALID_SORT_ORDERS))
            raise ValueError(f"Invalid sortby '{self.sortby}'. Must be one of: {allowed}.")
        if self.page is not None and self.page < 1:
            raise ValueError("Parameter 'page' must be >= 1 when provided.")

    def to_query_params(self) -> dict[str, str | int]:
        """Serialize validated fields into GNews `/search` query parameters."""
        params: dict[str, str | int] = {
            "q": self.q.strip(),
            "max": self.max_results,
        }
        optional_mapping: dict[str, str | int | None] = {
            "lang": self.lang.strip() if self.lang else None,
            "country": self.country.strip() if self.country else None,
            "in": self.in_fields.strip() if self.in_fields else None,
            "from": self.from_dt.strip() if self.from_dt else None,
            "to": self.to_dt.strip() if self.to_dt else None,
            "sortby": self.sortby,
            "page": self.page,
        }
        for key, value in optional_mapping.items():
            if value is not None and value != "":
                params[key] = value
        return params


@dataclass(frozen=True)
class GNewsArticle:
    """Normalized article record parsed from a GNews API v4 response item."""

    title: str
    url: str
    description: str | None = None
    content: str | None = None
    image_url: str | None = None
    published_at: str | None = None
    source_name: str | None = None
    source_url: str | None = None


@dataclass(frozen=True)
class GNewsSearchResponse:
    """Structured result returned by `GNewsProviderClient.search_articles`."""

    query: str
    total_articles: int
    articles: tuple[GNewsArticle, ...]


def _clean_optional_str(value: Any) -> str | None:
    """Normalize optional string metadata, converting blank or non-str values to None."""
    if not isinstance(value, str):
        return None
    cleaned = value.strip()
    return cleaned or None


def _extract_error_detail(response: httpx.Response) -> str:
    """Extract a safe error message from GNews JSON error formats without leaking keys."""
    try:
        payload = response.json()
    except ValueError:
        return f"HTTP {response.status_code}"

    if isinstance(payload, dict) and "errors" in payload:
        errors = payload["errors"]
        if isinstance(errors, list) and errors:
            return "; ".join(str(item) for item in errors)
        if isinstance(errors, dict) and errors:
            return "; ".join(f"{key}: {val}" for key, val in errors.items())
    return f"HTTP {response.status_code}"


def parse_gnews_search_response(payload: Any, query: str = "") -> GNewsSearchResponse:
    """Parse and validate a raw GNews v4 `/search` JSON dictionary."""
    if not isinstance(payload, dict):
        raise GNewsResponseError("GNews response JSON must be an object.")

    raw_articles = payload.get("articles")
    if raw_articles is None:
        raise GNewsResponseError("GNews response JSON is missing required 'articles' field.")
    if not isinstance(raw_articles, list):
        raise GNewsResponseError("GNews response field 'articles' must be a list.")

    raw_total = payload.get("totalArticles", len(raw_articles))
    if isinstance(raw_total, bool) or not isinstance(raw_total, int) or raw_total < 0:
        raise GNewsResponseError("GNews response field 'totalArticles' must be a non-negative integer.")

    parsed_articles: list[GNewsArticle] = []
    for idx, item in enumerate(raw_articles):
        if not isinstance(item, dict):
            raise GNewsResponseError(f"GNews article at index {idx} must be an object.")

        title = _clean_optional_str(item.get("title"))
        url = _clean_optional_str(item.get("url"))
        if not title or not url:
            raise GNewsResponseError(
                f"GNews article at index {idx} is missing required 'title' or 'url'."
            )

        raw_source = item.get("source")
        source_dict = raw_source if isinstance(raw_source, dict) else {}

        parsed_articles.append(
            GNewsArticle(
                title=title,
                url=url,
                description=_clean_optional_str(item.get("description")),
                content=_clean_optional_str(item.get("content")),
                image_url=_clean_optional_str(item.get("image")),
                published_at=_clean_optional_str(item.get("publishedAt")),
                source_name=_clean_optional_str(source_dict.get("name")),
                source_url=_clean_optional_str(source_dict.get("url")),
            )
        )

    return GNewsSearchResponse(
        query=query,
        total_articles=raw_total,
        articles=tuple(parsed_articles),
    )


class GNewsProviderClient:
    """HTTP provider client for GNews API v4 (isolated from persistence and NLP).

    Sends the API key via the `X-Api-Key` header so credentials are not exposed
    in query strings or URLs. Never logs or embeds the API key in exceptions.
    """

    def __init__(
        self,
        api_key: str | None = None,
        base_url: str = GNEWS_API_BASE_URL,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        http_client: httpx.Client | None = None,
    ) -> None:
        self._explicit_api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self._http_client = http_client

    def _resolve_api_key(self) -> str:
        """Resolve GNEWS_API_KEY at request time without logging or caching secrets."""
        raw_key = (
            self._explicit_api_key
            if self._explicit_api_key is not None
            else os.getenv("GNEWS_API_KEY")
        )
        cleaned = raw_key.strip() if isinstance(raw_key, str) else ""
        if not cleaned:
            raise GNewsConfigurationError(
                "GNEWS_API_KEY is not configured. Set it in `.env` or the environment."
            )
        return cleaned

    def _raise_for_error_status(self, response: httpx.Response) -> None:
        """Map GNews HTTP error statuses into typed provider exceptions."""
        status = response.status_code
        detail = _extract_error_detail(response)

        if status == 401:
            raise GNewsAuthenticationError(
                f"GNews API authentication failed (401 Unauthorized): {detail}",
                status_code=status,
            )
        if status == 403:
            raise GNewsAuthenticationError(
                f"GNews API access forbidden or daily quota exhausted (403 Forbidden): {detail}",
                status_code=status,
            )
        if status == 429:
            raise GNewsRateLimitError(
                f"GNews API rate limit exceeded (429 Too Many Requests): {detail}",
                status_code=status,
            )
        if status >= 400:
            raise GNewsRequestError(
                f"GNews API request failed ({status}): {detail}",
                status_code=status,
            )

    def _execute_get(
        self,
        url: str,
        params: dict[str, str | int],
        headers: dict[str, str],
    ) -> httpx.Response:
        """Execute a GET request using an injected client or a scoped httpx.Client."""
        if self._http_client is not None:
            return self._http_client.get(
                url,
                params=params,
                headers=headers,
                timeout=self.timeout,
            )
        with httpx.Client(timeout=self.timeout) as client:
            return client.get(url, params=params, headers=headers)

    def search_articles(self, search_params: GNewsSearchParams) -> GNewsSearchResponse:
        """Query the GNews `/search` endpoint and return normalized articles."""
        api_key = self._resolve_api_key()
        url = f"{self.base_url}{GNEWS_SEARCH_ENDPOINT}"
        params = search_params.to_query_params()
        headers = {
            "X-Api-Key": api_key,
            "Accept": "application/json",
        }

        try:
            response = self._execute_get(url=url, params=params, headers=headers)
        except httpx.TimeoutException as exc:
            raise GNewsRequestError(
                f"GNews API request timed out after {self.timeout:.1f}s."
            ) from exc
        except httpx.RequestError as exc:
            raise GNewsRequestError(
                "Failed to connect to the GNews API service."
            ) from exc

        self._raise_for_error_status(response)

        try:
            payload = response.json()
        except ValueError as exc:
            raise GNewsResponseError(
                "GNews API returned an invalid JSON payload.",
                status_code=response.status_code,
            ) from exc

        return parse_gnews_search_response(payload, query=search_params.q.strip())
