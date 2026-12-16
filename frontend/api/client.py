"""Reusable HTTP client for communicating with the MarketMosaic FastAPI backend."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Generic, TypeVar

import requests

from config import API_BASE_URL, API_TIMEOUT_SECONDS

T = TypeVar("T")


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
        **kwargs: Any,
    ) -> ApiResult[Any]:
        """Execute an HTTP request and normalize connection, HTTP, and JSON errors."""
        try:
            response = self._session.request(
                method=method,
                url=self._url(path),
                timeout=self.timeout,
                **kwargs,
            )
        except requests.Timeout:
            return ApiResult(
                ok=False,
                error=f"Request to {self.base_url} timed out after {self.timeout:.1f}s.",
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

