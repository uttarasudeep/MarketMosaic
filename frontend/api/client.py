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
# Sized for initial ProsusAI/finbert model loading and CPU inference
DEFAULT_SENTIMENT_ANALYSIS_TIMEOUT_SECONDS: float = 120.0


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
class RiskFactorRecord:
    """Typed frontend representation of a backend RiskFactorResponse object."""

    name: str
    label: str
    status: str
    score: float | None
    weight: float
    effective_weight: float
    weighted_contribution: float | None
    evidence: dict[str, Any]
    reason: str
    unavailable_reason: str | None = None

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> RiskFactorRecord:
        raw_score = payload.get("score")
        raw_contrib = payload.get("weighted_contribution")
        raw_evidence = payload.get("evidence")
        return cls(
            name=str(payload["name"]),
            label=str(payload["label"]),
            status=str(payload["status"]),
            score=float(raw_score) if raw_score is not None else None,
            weight=float(payload["weight"]),
            effective_weight=float(payload["effective_weight"]),
            weighted_contribution=(
                float(raw_contrib) if raw_contrib is not None else None
            ),
            evidence=dict(raw_evidence) if isinstance(raw_evidence, dict) else {},
            reason=str(payload["reason"]),
            unavailable_reason=(
                str(payload["unavailable_reason"])
                if payload.get("unavailable_reason") is not None
                else None
            ),
        )


@dataclass(frozen=True)
class RiskAssessmentRecord:
    """Typed frontend representation of a backend RiskAssessmentResponse object."""

    id: int
    article_id: int
    risk_score: float | None
    risk_level: str
    coverage_ratio: float
    min_coverage_threshold: float
    is_sufficient_coverage: bool
    indicators_evaluated: int
    indicators_unavailable: int
    evaluated_indicator_names: list[str]
    risk_factors: list[RiskFactorRecord]
    explanation: str
    methodology_note: str
    assessed_at: str

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> RiskAssessmentRecord:
        raw_factors = payload.get("risk_factors")
        if not isinstance(raw_factors, list):
            raise ValueError("Expected 'risk_factors' list in risk assessment payload.")
        factors = [
            RiskFactorRecord.from_dict(item)
            for item in raw_factors
            if isinstance(item, dict)
        ]
        if len(factors) != len(raw_factors):
            raise ValueError("Expected object elements in 'risk_factors'.")

        raw_eval_names = payload.get("evaluated_indicator_names", [])
        if not isinstance(raw_eval_names, list):
            raise ValueError("Expected 'evaluated_indicator_names' list.")

        raw_score = payload.get("risk_score")
        return cls(
            id=int(payload["id"]),
            article_id=int(payload["article_id"]),
            risk_score=float(raw_score) if raw_score is not None else None,
            risk_level=str(payload["risk_level"]),
            coverage_ratio=float(payload["coverage_ratio"]),
            min_coverage_threshold=float(payload["min_coverage_threshold"]),
            is_sufficient_coverage=bool(payload["is_sufficient_coverage"]),
            indicators_evaluated=int(payload["indicators_evaluated"]),
            indicators_unavailable=int(payload["indicators_unavailable"]),
            evaluated_indicator_names=[str(name) for name in raw_eval_names],
            risk_factors=factors,
            explanation=str(payload["explanation"]),
            methodology_note=str(payload["methodology_note"]),
            assessed_at=str(payload["assessed_at"]),
        )


@dataclass(frozen=True)
class RiskRecord(RiskAssessmentRecord):
    """Typed frontend representation of a backend RiskRecordResponse object."""

    headline: str = ""
    article_url: str = ""
    publisher: str | None = None
    published_at: str | None = None
    company_id: int | None = None
    company_symbol: str | None = None
    company_name: str | None = None

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> RiskRecord:
        base = RiskAssessmentRecord.from_dict(payload)
        return cls(
            id=base.id,
            article_id=base.article_id,
            risk_score=base.risk_score,
            risk_level=base.risk_level,
            coverage_ratio=base.coverage_ratio,
            min_coverage_threshold=base.min_coverage_threshold,
            is_sufficient_coverage=base.is_sufficient_coverage,
            indicators_evaluated=base.indicators_evaluated,
            indicators_unavailable=base.indicators_unavailable,
            evaluated_indicator_names=base.evaluated_indicator_names,
            risk_factors=base.risk_factors,
            explanation=base.explanation,
            methodology_note=base.methodology_note,
            assessed_at=base.assessed_at,
            headline=str(payload["headline"]),
            article_url=str(payload["article_url"]),
            publisher=(
                str(payload["publisher"]) if payload.get("publisher") is not None else None
            ),
            published_at=(
                str(payload["published_at"])
                if payload.get("published_at") is not None
                else None
            ),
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
class RiskHistoryResponse:
    """Typed frontend representation of GET /api/risk/article/{article_id}."""

    article_id: int
    total: int
    items: list[RiskAssessmentRecord]

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> RiskHistoryResponse:
        raw_items = payload.get("items")
        if not isinstance(raw_items, list):
            raise ValueError("Expected 'items' list in risk history response.")
        items: list[RiskAssessmentRecord] = []
        for item in raw_items:
            if not isinstance(item, dict):
                raise ValueError("Expected object elements in risk history 'items'.")
            items.append(RiskAssessmentRecord.from_dict(item))
        return cls(
            article_id=int(payload["article_id"]),
            total=int(payload["total"]),
            items=items,
        )


@dataclass(frozen=True)
class RiskListResponse:
    """Paginated risk assessment response returned by GET /api/risk."""

    total: int
    limit: int
    offset: int
    items: list[RiskRecord]

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> RiskListResponse:
        raw_items = payload.get("items")
        if not isinstance(raw_items, list):
            raise ValueError("Expected 'items' list in risk list response.")
        items: list[RiskRecord] = []
        for item in raw_items:
            if not isinstance(item, dict):
                raise ValueError("Expected object elements in risk list 'items'.")
            items.append(RiskRecord.from_dict(item))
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
class RiskFactorRecord:
    """Typed frontend representation of a backend RiskFactorResponse object."""

    name: str
    label: str
    status: str
    score: float | None
    weight: float
    effective_weight: float
    weighted_contribution: float | None
    evidence: dict[str, Any]
    reason: str
    unavailable_reason: str | None = None

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> RiskFactorRecord:
        raw_score = payload.get("score")
        raw_contrib = payload.get("weighted_contribution")
        raw_evidence = payload.get("evidence")
        return cls(
            name=str(payload["name"]),
            label=str(payload["label"]),
            status=str(payload["status"]),
            score=float(raw_score) if raw_score is not None else None,
            weight=float(payload["weight"]),
            effective_weight=float(payload["effective_weight"]),
            weighted_contribution=(
                float(raw_contrib) if raw_contrib is not None else None
            ),
            evidence=dict(raw_evidence) if isinstance(raw_evidence, dict) else {},
            reason=str(payload["reason"]),
            unavailable_reason=(
                str(payload["unavailable_reason"])
                if payload.get("unavailable_reason") is not None
                else None
            ),
        )


@dataclass(frozen=True)
class RiskAssessmentRecord:
    """Typed frontend representation of a backend RiskAssessmentResponse object."""

    id: int
    article_id: int
    risk_score: float | None
    risk_level: str
    coverage_ratio: float
    min_coverage_threshold: float
    is_sufficient_coverage: bool
    indicators_evaluated: int
    indicators_unavailable: int
    evaluated_indicator_names: list[str]
    risk_factors: list[RiskFactorRecord]
    explanation: str
    methodology_note: str
    assessed_at: str

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> RiskAssessmentRecord:
        raw_factors = payload.get("risk_factors")
        if not isinstance(raw_factors, list):
            raise ValueError("Expected 'risk_factors' list in risk assessment payload.")
        factors = [
            RiskFactorRecord.from_dict(item)
            for item in raw_factors
            if isinstance(item, dict)
        ]
        if len(factors) != len(raw_factors):
            raise ValueError("Expected object elements in 'risk_factors'.")

        raw_eval_names = payload.get("evaluated_indicator_names", [])
        if not isinstance(raw_eval_names, list):
            raise ValueError("Expected 'evaluated_indicator_names' list.")

        raw_score = payload.get("risk_score")
        return cls(
            id=int(payload["id"]),
            article_id=int(payload["article_id"]),
            risk_score=float(raw_score) if raw_score is not None else None,
            risk_level=str(payload["risk_level"]),
            coverage_ratio=float(payload["coverage_ratio"]),
            min_coverage_threshold=float(payload["min_coverage_threshold"]),
            is_sufficient_coverage=bool(payload["is_sufficient_coverage"]),
            indicators_evaluated=int(payload["indicators_evaluated"]),
            indicators_unavailable=int(payload["indicators_unavailable"]),
            evaluated_indicator_names=[str(name) for name in raw_eval_names],
            risk_factors=factors,
            explanation=str(payload["explanation"]),
            methodology_note=str(payload["methodology_note"]),
            assessed_at=str(payload["assessed_at"]),
        )


@dataclass(frozen=True)
class RiskRecord(RiskAssessmentRecord):
    """Typed frontend representation of a backend RiskRecordResponse object."""

    headline: str = ""
    article_url: str = ""
    publisher: str | None = None
    published_at: str | None = None
    company_id: int | None = None
    company_symbol: str | None = None
    company_name: str | None = None

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> RiskRecord:
        base = RiskAssessmentRecord.from_dict(payload)
        return cls(
            id=base.id,
            article_id=base.article_id,
            risk_score=base.risk_score,
            risk_level=base.risk_level,
            coverage_ratio=base.coverage_ratio,
            min_coverage_threshold=base.min_coverage_threshold,
            is_sufficient_coverage=base.is_sufficient_coverage,
            indicators_evaluated=base.indicators_evaluated,
            indicators_unavailable=base.indicators_unavailable,
            evaluated_indicator_names=base.evaluated_indicator_names,
            risk_factors=base.risk_factors,
            explanation=base.explanation,
            methodology_note=base.methodology_note,
            assessed_at=base.assessed_at,
            headline=str(payload["headline"]),
            article_url=str(payload["article_url"]),
            publisher=(
                str(payload["publisher"]) if payload.get("publisher") is not None else None
            ),
            published_at=(
                str(payload["published_at"])
                if payload.get("published_at") is not None
                else None
            ),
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
class RiskHistoryResponse:
    """Typed frontend representation of GET /api/risk/article/{article_id}."""

    article_id: int
    total: int
    items: list[RiskAssessmentRecord]

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> RiskHistoryResponse:
        raw_items = payload.get("items")
        if not isinstance(raw_items, list):
            raise ValueError("Expected 'items' list in risk history response.")
        items: list[RiskAssessmentRecord] = []
        for item in raw_items:
            if not isinstance(item, dict):
                raise ValueError("Expected object elements in risk history 'items'.")
            items.append(RiskAssessmentRecord.from_dict(item))
        return cls(
            article_id=int(payload["article_id"]),
            total=int(payload["total"]),
            items=items,
        )


@dataclass(frozen=True)
class RiskListResponse:
    """Paginated risk assessment response returned by GET /api/risk."""

    total: int
    limit: int
    offset: int
    items: list[RiskRecord]

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> RiskListResponse:
        raw_items = payload.get("items")
        if not isinstance(raw_items, list):
            raise ValueError("Expected 'items' list in risk list response.")
        items: list[RiskRecord] = []
        for item in raw_items:
            if not isinstance(item, dict):
                raise ValueError("Expected object elements in risk list 'items'.")
            items.append(RiskRecord.from_dict(item))
        return cls(
            total=int(payload["total"]),
            limit=int(payload["limit"]),
            offset=int(payload["offset"]),
            items=items,
        )


@dataclass(frozen=True)
class StockObservationRecord:
    """Typed frontend representation of a backend StockObservationResponse object."""

    id: int
    company_id: int
    symbol: str
    company_name: str
    price: float
    recorded_at: str
    data_source: str
    data_type: str
    open_price: float | None = None
    high_price: float | None = None
    low_price: float | None = None
    close_price: float | None = None
    volume: int | None = None
    collected_at: str | None = None

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> StockObservationRecord:
        return cls(
            id=int(payload["id"]),
            company_id=int(payload["company_id"]),
            symbol=str(payload["symbol"]),
            company_name=str(payload["company_name"]),
            price=float(payload["price"]),
            open_price=float(payload["open_price"]) if payload.get("open_price") is not None else None,
            high_price=float(payload["high_price"]) if payload.get("high_price") is not None else None,
            low_price=float(payload["low_price"]) if payload.get("low_price") is not None else None,
            close_price=float(payload["close_price"]) if payload.get("close_price") is not None else None,
            volume=int(payload["volume"]) if payload.get("volume") is not None else None,
            recorded_at=str(payload["recorded_at"]),
            collected_at=str(payload["collected_at"]) if payload.get("collected_at") is not None else None,
            data_source=str(payload["data_source"]),
            data_type=str(payload["data_type"]),
        )


@dataclass(frozen=True)
class CompanyAnalyticsRecord:
    """Typed frontend representation of CompanyAnalyticsResponse from GET /api/market-data."""

    company_id: int
    data_type: str
    data_source: str | None
    observation_count: int
    valid_price_count: int
    duplicate_dates_skipped: int
    latest_recorded_at: str | None
    price_metrics: dict[str, Any]
    volatility_metrics: dict[str, Any]
    volume_metrics: dict[str, Any]
    price_volume_analysis: dict[str, Any]

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> CompanyAnalyticsRecord:
        return cls(
            company_id=int(payload["company_id"]),
            data_type=str(payload["data_type"]),
            data_source=str(payload["data_source"]) if payload.get("data_source") is not None else None,
            observation_count=int(payload["observation_count"]),
            valid_price_count=int(payload["valid_price_count"]),
            duplicate_dates_skipped=int(payload["duplicate_dates_skipped"]),
            latest_recorded_at=(
                str(payload["latest_recorded_at"]) if payload.get("latest_recorded_at") is not None else None
            ),
            price_metrics=dict(payload.get("price_metrics") or {}),
            volatility_metrics=dict(payload.get("volatility_metrics") or {}),
            volume_metrics=dict(payload.get("volume_metrics") or {}),
            price_volume_analysis=dict(payload.get("price_volume_analysis") or {}),
        )


@dataclass(frozen=True)
class MarketDataResponse:
    """Typed frontend representation of GET /api/market-data."""

    symbol: str | None
    company_id: int | None
    company_name: str | None
    data_type: str | None
    data_source: str | None
    available_sources: list[str]
    start_date: str | None
    end_date: str | None
    total: int
    items: list[StockObservationRecord]
    analytics: CompanyAnalyticsRecord | None = None

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> MarketDataResponse:
        raw_items = payload.get("items")
        if not isinstance(raw_items, list):
            raise ValueError("Expected 'items' list in market data response.")
        items: list[StockObservationRecord] = []
        for idx, item in enumerate(raw_items):
            if not isinstance(item, dict):
                raise ValueError(
                    "Expected object elements in market data 'items' "
                    f"(invalid entry at index {idx}: {type(item).__name__})."
                )
            items.append(StockObservationRecord.from_dict(item))
        raw_sources = payload.get("available_sources")
        sources = [str(s) for s in raw_sources] if isinstance(raw_sources, list) else []
        raw_analytics = payload.get("analytics")
        analytics = (
            CompanyAnalyticsRecord.from_dict(raw_analytics)
            if isinstance(raw_analytics, dict)
            else None
        )
        return cls(
            symbol=str(payload["symbol"]) if payload.get("symbol") is not None else None,
            company_id=int(payload["company_id"]) if payload.get("company_id") is not None else None,
            company_name=str(payload["company_name"]) if payload.get("company_name") is not None else None,
            data_type=str(payload["data_type"]) if payload.get("data_type") is not None else None,
            data_source=str(payload["data_source"]) if payload.get("data_source") is not None else None,
            available_sources=sources,
            start_date=str(payload["start_date"]) if payload.get("start_date") is not None else None,
            end_date=str(payload["end_date"]) if payload.get("end_date") is not None else None,
            total=int(payload["total"]),
            items=items,
            analytics=analytics,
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

    def analyse_article(
        self,
        article_id: int,
        timeout: float = DEFAULT_SENTIMENT_ANALYSIS_TIMEOUT_SECONDS,
    ) -> ApiResult[SentimentResultRecord]:
        """Call POST /api/sentiment/analyse/{article_id} to run and persist FinBERT sentiment."""
        result = self._request_json(
            "POST",
            f"/api/sentiment/analyse/{article_id}",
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

    def analyse_article_risk(
        self,
        article_id: int,
        data_type: str | None = None,
        data_source: str | None = None,
    ) -> ApiResult[RiskAssessmentRecord]:
        """Call POST /api/risk/analyse/{article_id} to compute and persist risk signals."""
        params: dict[str, str] = {}
        if data_type and data_type.strip():
            params["data_type"] = data_type.strip().lower()
        if data_source and data_source.strip():
            params["data_source"] = data_source.strip()

        result = self._request_json(
            "POST",
            f"/api/risk/analyse/{article_id}",
            params=params or None,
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
                error="Expected a JSON object from /api/risk/analyse/{article_id}.",
            )
        try:
            parsed = RiskAssessmentRecord.from_dict(result.data)
        except (KeyError, TypeError, ValueError) as exc:
            return ApiResult(
                ok=False,
                status_code=result.status_code,
                error=f"Malformed risk assessment payload: {exc}",
            )
        return ApiResult(ok=True, data=parsed, status_code=result.status_code)

    def get_article_risk_history(
        self, article_id: int
    ) -> ApiResult[RiskHistoryResponse]:
        """Call GET /api/risk/article/{article_id}."""
        result = self._request_json("GET", f"/api/risk/article/{article_id}")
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
                error="Expected a JSON object from /api/risk/article/{article_id}.",
            )
        try:
            parsed = RiskHistoryResponse.from_dict(result.data)
        except (KeyError, TypeError, ValueError) as exc:
            return ApiResult(
                ok=False,
                status_code=result.status_code,
                error=f"Malformed risk history payload: {exc}",
            )
        return ApiResult(ok=True, data=parsed, status_code=result.status_code)

    def list_risk_assessments(
        self,
        symbol: str | None = None,
        risk_level: str | None = None,
        min_score: float | None = None,
        max_score: float | None = None,
        q: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> ApiResult[RiskListResponse]:
        """Call GET /api/risk with optional filters and pagination."""
        params: dict[str, str | int | float] = {"limit": limit, "offset": offset}
        if symbol and symbol.strip():
            params["symbol"] = symbol.strip().upper()
        if risk_level and risk_level.strip():
            params["risk_level"] = risk_level.strip()
        if min_score is not None:
            params["min_score"] = min_score
        if max_score is not None:
            params["max_score"] = max_score
        if q and q.strip():
            params["q"] = q.strip()

        result = self._request_json("GET", "/api/risk", params=params)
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
                error="Expected a JSON object from /api/risk.",
            )
        try:
            parsed = RiskListResponse.from_dict(result.data)
        except (KeyError, TypeError, ValueError) as exc:
            return ApiResult(
                ok=False,
                status_code=result.status_code,
                error=f"Malformed risk list payload: {exc}",
            )
        return ApiResult(ok=True, data=parsed, status_code=result.status_code)

    def list_market_data(
        self,
        symbol: str | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
        data_type: str | None = None,
        data_source: str | None = None,
        include_analytics: bool = True,
    ) -> ApiResult[MarketDataResponse]:
        """Call GET /api/market-data with optional company, date range, type, and source filters."""
        params: dict[str, str | bool] = {"include_analytics": include_analytics}
        if symbol and symbol.strip():
            params["symbol"] = symbol.strip().upper()
        if start_date and start_date.strip():
            params["start_date"] = start_date.strip()
        if end_date and end_date.strip():
            params["end_date"] = end_date.strip()
        if data_type and data_type.strip():
            params["data_type"] = data_type.strip().lower()
        if data_source and data_source.strip():
            params["data_source"] = data_source.strip()

        result = self._request_json("GET", "/api/market-data", params=params)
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
                error="Expected a JSON object from /api/market-data.",
            )
        try:
            parsed = MarketDataResponse.from_dict(result.data)
        except (KeyError, TypeError, ValueError) as exc:
            return ApiResult(
                ok=False,
                status_code=result.status_code,
                error=f"Malformed market data payload: {exc}",
            )
        return ApiResult(ok=True, data=parsed, status_code=result.status_code)

