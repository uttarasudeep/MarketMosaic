"""Reusable HTTP client for communicating with the MarketMosaic FastAPI backend."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Generic, TypeVar

import requests

from config import API_BASE_URL, API_TIMEOUT_SECONDS

T = TypeVar("T")

# Sized for 8 sequential GNews calls (8 * 10.0s request timeout + 7 * 1.05s pacing = 87.35s)
DEFAULT_NEWS_INGEST_TIMEOUT_SECONDS: float = 95.0
DEFAULT_SINGLE_COMPANY_INGEST_TIMEOUT_SECONDS: float = 25.0


@dataclass(frozen=True)
class CompanyRecord:
    """Typed frontend representation of a backend CompanyResponse object."""

    id: int
    name: str
    symbol: str
    exchange: str
    sector: str | None = None
    created_at: str | None = None

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> CompanyRecord:
        """Construct a CompanyRecord from a validated backend JSON dictionary."""
        return cls(
            id=int(payload["id"]),
            name=str(payload["name"]),
            symbol=str(payload["symbol"]),
            exchange=str(payload["exchange"]),
            sector=str(payload["sector"]) if payload.get("sector") is not None else None,
            created_at=(
                str(payload["created_at"]) if payload.get("created_at") is not None else None
            ),
        )


@dataclass(frozen=True)
class NewsArticleRecord:
    """Typed frontend representation of a backend NewsArticleResponse object."""

    id: int
    headline: str
    article_url: str
    company_id: int | None = None
    company_name: str | None = None
    company_symbol: str | None = None
    publisher: str | None = None
    content: str | None = None
    published_at: str | None = None
    collected_at: str | None = None

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> NewsArticleRecord:
        """Construct a NewsArticleRecord from a validated backend JSON dictionary."""
        return cls(
            id=int(payload["id"]),
            company_id=int(payload["company_id"]) if payload.get("company_id") is not None else None,
            company_name=(
                str(payload["company_name"]) if payload.get("company_name") is not None else None
            ),
            company_symbol=(
                str(payload["company_symbol"]) if payload.get("company_symbol") is not None else None
            ),
            headline=str(payload["headline"]),
            publisher=str(payload["publisher"]) if payload.get("publisher") is not None else None,
            content=str(payload["content"]) if payload.get("content") is not None else None,
            article_url=str(payload["article_url"]),
            published_at=(
                str(payload["published_at"]) if payload.get("published_at") is not None else None
            ),
            collected_at=(
                str(payload["collected_at"]) if payload.get("collected_at") is not None else None
            ),
        )


@dataclass(frozen=True)
class NewsListResponse:
    """Paginated news response returned by GET /api/news."""

    total: int
    limit: int
    offset: int
    items: list[NewsArticleRecord]

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> NewsListResponse:
        raw_items = payload.get("items")
        if not isinstance(raw_items, list):
            raise ValueError("Expected 'items' list in news response.")
        items = [
            NewsArticleRecord.from_dict(item)
            for item in raw_items
            if isinstance(item, dict)
        ]
        return cls(
            total=int(payload["total"]),
            limit=int(payload["limit"]),
            offset=int(payload["offset"]),
            items=items,
        )


@dataclass(frozen=True)
class NewsIngestResponse:
    """Summary returned by POST /api/news/ingest."""

    total_fetched: int
    total_valid: int
    total_rejected: int
    total_inserted: int
    total_duplicates_skipped: int
    total_failed: int
    companies_queried: int
    companies_succeeded: int
    companies_failed: int
    collected_at: str
    company_results: list[dict[str, Any]]

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> NewsIngestResponse:
        raw_results = payload.get("company_results")
        if not isinstance(raw_results, list):
            raw_results = []
        return cls(
            total_fetched=int(payload["total_fetched"]),
            total_valid=int(payload["total_valid"]),
            total_rejected=int(payload["total_rejected"]),
            total_inserted=int(payload["total_inserted"]),
            total_duplicates_skipped=int(payload["total_duplicates_skipped"]),
            total_failed=int(payload["total_failed"]),
            companies_queried=int(payload["companies_queried"]),
            companies_succeeded=int(payload["companies_succeeded"]),
            companies_failed=int(payload["companies_failed"]),
            collected_at=str(payload["collected_at"]),
            company_results=[item for item in raw_results if isinstance(item, dict)],
        )


@dataclass(frozen=True)
class SentimentResultRecord:
    """Typed frontend representation of a backend SentimentResultResponse object."""

    id: int
    article_id: int
    positive_score: float
    negative_score: float
    neutral_score: float
    predicted_sentiment: str
    model_name: str
    analysed_at: str

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> SentimentResultRecord:
        """Construct a SentimentResultRecord from a validated backend JSON dictionary."""
        return cls(
            id=int(payload["id"]),
            article_id=int(payload["article_id"]),
            positive_score=float(payload["positive_score"]),
            negative_score=float(payload["negative_score"]),
            neutral_score=float(payload["neutral_score"]),
            predicted_sentiment=str(payload["predicted_sentiment"]),
            model_name=str(payload["model_name"]),
            analysed_at=str(payload["analysed_at"]),
        )


@dataclass(frozen=True)
class SentimentRecord:
    """Typed frontend representation of a backend SentimentRecordResponse object."""

    id: int
    article_id: int
    positive_score: float
    negative_score: float
    neutral_score: float
    predicted_sentiment: str
    model_name: str
    analysed_at: str
    headline: str
    company_id: int | None = None
    company_symbol: str | None = None
    company_name: str | None = None

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> SentimentRecord:
        """Construct a SentimentRecord from a validated backend JSON dictionary."""
        return cls(
            id=int(payload["id"]),
            article_id=int(payload["article_id"]),
            positive_score=float(payload["positive_score"]),
            negative_score=float(payload["negative_score"]),
            neutral_score=float(payload["neutral_score"]),
            predicted_sentiment=str(payload["predicted_sentiment"]),
            model_name=str(payload["model_name"]),
            analysed_at=str(payload["analysed_at"]),
            headline=str(payload["headline"]),
            company_id=(
                int(payload["company_id"]) if payload.get("company_id") is not None else None
            ),
            company_symbol=(
                str(payload["company_symbol"])
                if payload.get("company_symbol") is not None
                else None
            ),
            company_name=(
                str(payload["company_name"])
                if payload.get("company_name") is not None
                else None
            ),
        )


@dataclass(frozen=True)
class SentimentHistoryResponse:
    """Typed frontend representation of GET /api/sentiment/article/{article_id}/history."""

    article_id: int
    total: int
    items: list[SentimentResultRecord]

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> SentimentHistoryResponse:
        raw_items = payload.get("items")
        if not isinstance(raw_items, list):
            raise ValueError("Expected 'items' list in sentiment history response.")
        items: list[SentimentResultRecord] = []
        for item in raw_items:
            if not isinstance(item, dict):
                raise ValueError("Expected object elements in sentiment history 'items'.")
            items.append(SentimentResultRecord.from_dict(item))
        return cls(
            article_id=int(payload["article_id"]),
            total=int(payload["total"]),
            items=items,
        )


@dataclass(frozen=True)
class SentimentListResponse:
    """Paginated sentiment response returned by GET /api/sentiment."""

    total: int
    limit: int
    offset: int
    items: list[SentimentRecord]

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> SentimentListResponse:
        raw_items = payload.get("items")
        if not isinstance(raw_items, list):
            raise ValueError("Expected 'items' list in sentiment list response.")
        items: list[SentimentRecord] = []
        for item in raw_items:
            if not isinstance(item, dict):
                raise ValueError("Expected object elements in sentiment list 'items'.")
            items.append(SentimentRecord.from_dict(item))
        return cls(
            total=int(payload["total"]),
            limit=int(payload["limit"]),
            offset=int(payload["offset"]),
            items=items,
        )


@dataclass(frozen=True)
class ApiResult(Generic[T]):
    """Predictable response wrapper so callers handle offline/error states cleanly."""

    ok: bool
    data: T | None = None
    status_code: int | None = None
    error: str | None = None
    is_connection_error: bool = False


class MarketMosaicApiClient:
    """Resilient Requests-based client for the existing MarketMosaic FastAPI routes."""

    def __init__(
        self,
        base_url: str = API_BASE_URL,
        timeout: float = API_TIMEOUT_SECONDS,
        session: requests.Session | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self._session = session or requests.Session()

    def _url(self, path: str) -> str:
        normalized = path if path.startswith("/") else f"/{path}"
        return f"{self.base_url}{normalized}"

    @staticmethod
    def _extract_error_detail(response: requests.Response) -> str:
        """Extract a human-readable detail message from an HTTP error response."""
        try:
            payload = response.json()
            if isinstance(payload, dict) and "detail" in payload:
                return str(payload["detail"])
        except ValueError:
            pass
        return f"Backend returned HTTP {response.status_code}."

    def _request_json(
        self,
        method: str,
        path: str,
        timeout: float | None = None,
        **kwargs: Any,
    ) -> ApiResult[Any]:
        """Execute an HTTP request and normalize connection, HTTP, and JSON errors."""
        effective_timeout = self.timeout if timeout is None else timeout
        try:
            response = self._session.request(
                method=method,
                url=self._url(path),
                timeout=effective_timeout,
                **kwargs,
            )
        except requests.Timeout:
            return ApiResult(
                ok=False,
                error=f"Request to {self.base_url} timed out after {effective_timeout:.1f}s.",
                is_connection_error=True,
            )
        except requests.ConnectionError:
            return ApiResult(
                ok=False,
                error=f"Cannot reach MarketMosaic backend at {self.base_url}.",
                is_connection_error=True,
            )
        except requests.RequestException as exc:
            return ApiResult(
                ok=False,
                error=f"Unexpected HTTP client error: {exc}",
                is_connection_error=True,
            )

        if not response.ok:
            return ApiResult(
                ok=False,
                status_code=response.status_code,
                error=self._extract_error_detail(response),
            )

        try:
            payload = response.json()
        except ValueError:
            return ApiResult(
                ok=False,
                status_code=response.status_code,
                error="Backend returned an invalid JSON payload.",
            )

        return ApiResult(ok=True, data=payload, status_code=response.status_code)

    def check_health(self) -> ApiResult[dict[str, str]]:
        """Call GET /health to verify backend reachability and version."""
        result = self._request_json("GET", "/health")
        if not result.ok:
            return ApiResult(
                ok=False,
                status_code=result.status_code,
                error=result.error,
                is_connection_error=result.is_connection_error,
            )
        if not isinstance(result.data, dict):
            return ApiResult(
                ok=False,
                status_code=result.status_code,
                error="Unexpected health response format from backend.",
            )
        return ApiResult(
            ok=True,
            data={str(k): str(v) for k, v in result.data.items()},
            status_code=result.status_code,
        )

    def list_companies(self) -> ApiResult[list[CompanyRecord]]:
        """Call GET /api/companies and parse tracked companies."""
        result = self._request_json("GET", "/api/companies")
        if not result.ok:
            return ApiResult(
                ok=False,
                status_code=result.status_code,
                error=result.error,
                is_connection_error=result.is_connection_error,
            )
        if not isinstance(result.data, list):
            return ApiResult(
                ok=False,
                status_code=result.status_code,
                error="Expected a list of companies from /api/companies.",
            )
        try:
            companies = [
                CompanyRecord.from_dict(item)
                for item in result.data
                if isinstance(item, dict)
            ]
        except (KeyError, TypeError, ValueError) as exc:
            return ApiResult(
                ok=False,
                status_code=result.status_code,
                error=f"Malformed company record in backend response: {exc}",
            )
        return ApiResult(ok=True, data=companies, status_code=result.status_code)

    def get_company(self, company_id: int) -> ApiResult[CompanyRecord]:
        """Call GET /api/companies/{company_id}."""
        result = self._request_json("GET", f"/api/companies/{company_id}")
        if not result.ok:
            return ApiResult(
                ok=False,
                status_code=result.status_code,
                error=result.error,
                is_connection_error=result.is_connection_error,
            )
        if not isinstance(result.data, dict):
            return ApiResult(
                ok=False,
                status_code=result.status_code,
                error="Unexpected response format from /api/companies/{id}.",
            )
        try:
            company = CompanyRecord.from_dict(result.data)
        except (KeyError, TypeError, ValueError) as exc:
            return ApiResult(
                ok=False,
                status_code=result.status_code,
                error=f"Malformed company payload: {exc}",
            )
        return ApiResult(ok=True, data=company, status_code=result.status_code)

    def create_company(
        self,
        name: str,
        symbol: str,
        exchange: str = "NSE",
        sector: str | None = None,
    ) -> ApiResult[CompanyRecord]:
        """Call POST /api/companies to register a new company."""
        payload: dict[str, Any] = {
            "name": name.strip(),
            "symbol": symbol.strip().upper(),
            "exchange": exchange.strip().upper(),
            "sector": sector.strip() if sector and sector.strip() else None,
        }
        result = self._request_json("POST", "/api/companies", json=payload)
        if not result.ok:
            return ApiResult(
                ok=False,
                status_code=result.status_code,
                error=result.error,
                is_connection_error=result.is_connection_error,
            )
        if not isinstance(result.data, dict):
            return ApiResult(
                ok=False,
                status_code=result.status_code,
                error="Unexpected response format after creating company.",
            )
        try:
            company = CompanyRecord.from_dict(result.data)
        except (KeyError, TypeError, ValueError) as exc:
            return ApiResult(
                ok=False,
                status_code=result.status_code,
                error=f"Malformed created company payload: {exc}",
            )
        return ApiResult(ok=True, data=company, status_code=result.status_code)

    def delete_company(self, company_id: int) -> ApiResult[dict[str, Any]]:
        """Call DELETE /api/companies/{company_id}."""
        result = self._request_json("DELETE", f"/api/companies/{company_id}")
        if not result.ok:
            return ApiResult(
                ok=False,
                status_code=result.status_code,
                error=result.error,
                is_connection_error=result.is_connection_error,
            )
        if not isinstance(result.data, dict):
            return ApiResult(
                ok=False,
                status_code=result.status_code,
                error="Unexpected response format after deleting company.",
            )
        return ApiResult(ok=True, data=result.data, status_code=result.status_code)

    def import_market_data_csv(
        self,
        filename: str,
        file_bytes: bytes,
        data_source: str,
        data_type: str,
    ) -> ApiResult[dict[str, Any]]:
        """Call POST /api/market-data/import with a CSV payload and provenance fields."""
        files = {"file": (filename, file_bytes, "text/csv")}
        form_data = {
            "data_source": data_source.strip(),
            "data_type": data_type.strip().lower(),
        }
        result = self._request_json(
            "POST",
            "/api/market-data/import",
            files=files,
            data=form_data,
        )
        if not result.ok:
            return ApiResult(
                ok=False,
                status_code=result.status_code,
                error=result.error,
                is_connection_error=result.is_connection_error,
            )
        if not isinstance(result.data, dict):
            return ApiResult(
                ok=False,
                status_code=result.status_code,
                error="Unexpected response format from /api/market-data/import.",
            )
        return ApiResult(ok=True, data=result.data, status_code=result.status_code)

    def list_news(
        self,
        symbol: str | None = None,
        q: str | None = None,
        publisher: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> ApiResult[NewsListResponse]:
        """Call GET /api/news with optional company, search, publisher, and paging filters."""
        params: dict[str, str | int] = {"limit": limit, "offset": offset}
        if symbol and symbol.strip():
            params["symbol"] = symbol.strip().upper()
        if q and q.strip():
            params["q"] = q.strip()
        if publisher and publisher.strip():
            params["publisher"] = publisher.strip()

        result = self._request_json("GET", "/api/news", params=params)
        if not result.ok:
            return ApiResult(
                ok=False,
                status_code=result.status_code,
                error=result.error,
                is_connection_error=result.is_connection_error,
            )
        if not isinstance(result.data, dict):
            return ApiResult(
                ok=False,
                status_code=result.status_code,
                error="Expected a JSON object from /api/news.",
            )
        try:
            parsed = NewsListResponse.from_dict(result.data)
        except (KeyError, TypeError, ValueError) as exc:
            return ApiResult(
                ok=False,
                status_code=result.status_code,
                error=f"Malformed news response payload: {exc}",
            )
        return ApiResult(ok=True, data=parsed, status_code=result.status_code)

    def ingest_news(
        self,
        symbol: str | None = None,
        max_articles_per_company: int = 10,
        timeout: float = DEFAULT_NEWS_INGEST_TIMEOUT_SECONDS,
    ) -> ApiResult[NewsIngestResponse]:
        """Call POST /api/news/ingest to trigger controlled backend news ingestion."""
        payload: dict[str, Any] = {
            "max_articles_per_company": max_articles_per_company,
        }
        if symbol and symbol.strip():
            payload["symbol"] = symbol.strip().upper()

        result = self._request_json(
            "POST",
            "/api/news/ingest",
            json=payload,
            timeout=timeout,
        )
        if not result.ok:
            return ApiResult(
                ok=False,
                status_code=result.status_code,
                error=result.error,
                is_connection_error=result.is_connection_error,
            )
        if not isinstance(result.data, dict):
            return ApiResult(
                ok=False,
                status_code=result.status_code,
                error="Unexpected response format from /api/news/ingest.",
            )
        try:
            parsed = NewsIngestResponse.from_dict(result.data)
        except (KeyError, TypeError, ValueError) as exc:
            return ApiResult(
                ok=False,
                status_code=result.status_code,
                error=f"Malformed news ingestion response: {exc}",
            )
        return ApiResult(ok=True, data=parsed, status_code=result.status_code)

    def analyse_article(self, article_id: int) -> ApiResult[SentimentResultRecord]:
        """Call POST /api/sentiment/analyse/{article_id} to run and persist FinBERT sentiment."""
        result = self._request_json("POST", f"/api/sentiment/analyse/{article_id}")
        if not result.ok:
            return ApiResult(
                ok=False,
                status_code=result.status_code,
                error=result.error,
                is_connection_error=result.is_connection_error,
            )
        if not isinstance(result.data, dict):
            return ApiResult(
                ok=False,
                status_code=result.status_code,
                error="Expected a JSON object from /api/sentiment/analyse/{article_id}.",
            )
        try:
            parsed = SentimentResultRecord.from_dict(result.data)
        except (KeyError, TypeError, ValueError) as exc:
            return ApiResult(
                ok=False,
                status_code=result.status_code,
                error=f"Malformed sentiment analysis payload: {exc}",
            )
        return ApiResult(ok=True, data=parsed, status_code=result.status_code)

    def get_sentiment_history(
        self, article_id: int
    ) -> ApiResult[SentimentHistoryResponse]:
        """Call GET /api/sentiment/article/{article_id}/history."""
        result = self._request_json(
            "GET", f"/api/sentiment/article/{article_id}/history"
        )
        if not result.ok:
            return ApiResult(
                ok=False,
                status_code=result.status_code,
                error=result.error,
                is_connection_error=result.is_connection_error,
            )
        if not isinstance(result.data, dict):
            return ApiResult(
                ok=False,
                status_code=result.status_code,
                error="Expected a JSON object from /api/sentiment/article/{article_id}/history.",
            )
        try:
            parsed = SentimentHistoryResponse.from_dict(result.data)
        except (KeyError, TypeError, ValueError) as exc:
            return ApiResult(
                ok=False,
                status_code=result.status_code,
                error=f"Malformed sentiment history payload: {exc}",
            )
        return ApiResult(ok=True, data=parsed, status_code=result.status_code)

    def list_sentiment_results(
        self,
        symbol: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> ApiResult[SentimentListResponse]:
        """Call GET /api/sentiment with optional symbol filter and pagination."""
        params: dict[str, str | int] = {"limit": limit, "offset": offset}
        if symbol and symbol.strip():
            params["symbol"] = symbol.strip().upper()

        result = self._request_json("GET", "/api/sentiment", params=params)
        if not result.ok:
            return ApiResult(
                ok=False,
                status_code=result.status_code,
                error=result.error,
                is_connection_error=result.is_connection_error,
            )
        if not isinstance(result.data, dict):
            return ApiResult(
                ok=False,
                status_code=result.status_code,
                error="Expected a JSON object from /api/sentiment.",
            )
        try:
            parsed = SentimentListResponse.from_dict(result.data)
        except (KeyError, TypeError, ValueError) as exc:
            return ApiResult(
                ok=False,
                status_code=result.status_code,
                error=f"Malformed sentiment list payload: {exc}",
            )
        return ApiResult(ok=True, data=parsed, status_code=result.status_code)

