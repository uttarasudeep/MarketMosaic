"""Pydantic schemas for financial news ingestion and listing endpoints."""

from __future__ import annotations

from pydantic import BaseModel, Field, field_validator


class NewsIngestRequest(BaseModel):
    """Optional request payload to configure a controlled GNews ingestion run."""

    symbol: str | None = Field(
        default=None,
        min_length=1,
        max_length=20,
        description="Optional NSE/BSE company symbol to restrict ingestion to one issuer.",
        examples=["HDFCBANK"],
    )
    max_articles_per_company: int = Field(
        default=10,
        ge=1,
        le=10,
        description="Maximum articles requested per company (capped at 10 for free tier).",
    )
    lang: str = Field(default="en", min_length=2, max_length=5)
    country: str = Field(default="in", min_length=2, max_length=5)

    @field_validator("symbol")
    @classmethod
    def normalize_symbol(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip().upper()
        if not cleaned:
            raise ValueError("symbol must not be blank when provided.")
        return cleaned

    @field_validator("lang", "country")
    @classmethod
    def normalize_locale(cls, value: str) -> str:
        cleaned = value.strip().lower()
        if not cleaned:
            raise ValueError("Locale code must not be blank.")
        return cleaned


class CompanyIngestionResultResponse(BaseModel):
    """Per-company breakdown for a completed news ingestion run."""

    company_id: int
    symbol: str
    company_name: str
    query: str
    status: str
    fetched_count: int
    valid_count: int
    rejected_count: int
    error: str | None = None


class NewsIngestResponse(BaseModel):
    """Aggregate statistics returned by `POST /api/news/ingest`."""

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
    company_results: list[CompanyIngestionResultResponse]


class NewsArticleResponse(BaseModel):
    """Persisted financial news article enriched with company metadata."""

    id: int
    company_id: int | None = None
    company_name: str | None = None
    company_symbol: str | None = None
    headline: str
    publisher: str | None = None
    content: str | None = None
    article_url: str
    published_at: str | None = None
    collected_at: str | None = None


class NewsListResponse(BaseModel):
    """Paginated response returned by `GET /api/news`."""

    total: int
    limit: int
    offset: int
    items: list[NewsArticleResponse]
