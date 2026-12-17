"""API routes for controlled financial news ingestion and persisted article retrieval."""

from __future__ import annotations

from pathlib import Path
import sqlite3

from fastapi import APIRouter, Body, Depends, HTTPException, Query, status

from app.config import settings
from app.schemas.news import (
    CompanyIngestionResultResponse,
    NewsArticleResponse,
    NewsIngestRequest,
    NewsIngestResponse,
    NewsListResponse,
)
from app.services.gnews_provider import GNewsConfigurationError, GNewsProviderClient
from app.services.news_ingestion import ingest_company_news
from app.services.news_persistence import query_news_articles

router = APIRouter(prefix="/api/news", tags=["News"])


def get_database_path() -> Path:
    """Return the configured SQLite database path."""
    return settings.database_path


def get_gnews_client() -> GNewsProviderClient:
    """Provide a GNewsProviderClient instance (overridable in tests)."""
    return GNewsProviderClient()


def _clean_optional_filter(value: str | None, field_name: str) -> str | None:
    """Trim optional string query parameters and reject whitespace-only values."""
    if value is None:
        return None
    cleaned = value.strip()
    if not cleaned:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Query parameter '{field_name}' must not be blank when provided.",
        )
    return cleaned


@router.post(
    "/ingest",
    response_model=NewsIngestResponse,
    status_code=status.HTTP_200_OK,
    summary="Trigger controlled GNews financial news ingestion",
    description=(
        "Fetches delayed (12-hour standard free tier) financial news for tracked "
        "NSE companies from GNews v4, cleans and validates articles, deduplicates "
        "by article_url, and persists new records into SQLite news_articles."
    ),
)
def ingest_news_endpoint(
    payload: NewsIngestRequest | None = Body(default=None),
    db_path: Path = Depends(get_database_path),
    provider_client: GNewsProviderClient = Depends(get_gnews_client),
) -> NewsIngestResponse:
    """Run a controlled news ingestion pass for all tracked companies or one symbol."""
    request_cfg = payload or NewsIngestRequest()

    try:
        summary = ingest_company_news(
            db_path=db_path,
            symbol=request_cfg.symbol,
            provider_client=provider_client,
            max_articles_per_company=request_cfg.max_articles_per_company,
            lang=request_cfg.lang,
            country=request_cfg.country,
        )
    except LookupError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    except GNewsConfigurationError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="News provider API key is not configured on the backend.",
        ) from exc
    except sqlite3.Error as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="A database error occurred while persisting news articles.",
        ) from exc

    if summary.companies_succeeded == 0 and summary.companies_failed > 0:
        first_failure = next(
            (item for item in summary.company_results if item.status == "failed"),
            None,
        )
        if first_failure is not None:
            if first_failure.error_type == "rate_limit":
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail="News provider rate limit exceeded. Please retry later.",
                )
            if first_failure.error_type == "authentication":
                raise HTTPException(
                    status_code=status.HTTP_502_BAD_GATEWAY,
                    detail="News provider authentication or quota check failed.",
                )
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=first_failure.error or "News provider request failed.",
            )

    return NewsIngestResponse(
        total_fetched=summary.total_fetched,
        total_valid=summary.total_valid,
        total_rejected=summary.total_rejected,
        total_inserted=summary.total_inserted,
        total_duplicates_skipped=summary.total_duplicates_skipped,
        total_failed=summary.total_failed,
        companies_queried=summary.companies_queried,
        companies_succeeded=summary.companies_succeeded,
        companies_failed=summary.companies_failed,
        collected_at=summary.collected_at,
        company_results=[
            CompanyIngestionResultResponse(
                company_id=item.company_id,
                symbol=item.symbol,
                company_name=item.company_name,
                query=item.query,
                status=item.status,
                fetched_count=item.fetched_count,
                valid_count=item.valid_count,
                rejected_count=item.rejected_count,
                error=item.error,
            )
            for item in summary.company_results
        ],
    )


@router.get(
    "",
    response_model=NewsListResponse,
    status_code=status.HTTP_200_OK,
    summary="List persisted financial news articles",
    description=(
        "Retrieve persisted news articles joined with company metadata, with "
        "optional company symbol filter, headline/snippet search, publisher filter, "
        "and pagination."
    ),
)
def list_news_endpoint(
    symbol: str | None = Query(
        default=None,
        min_length=1,
        max_length=20,
        description="Filter articles by tracked company symbol (e.g. HDFCBANK).",
    ),
    q: str | None = Query(
        default=None,
        min_length=1,
        max_length=200,
        description="Case-insensitive substring search across headline and snippet.",
    ),
    publisher: str | None = Query(
        default=None,
        min_length=1,
        max_length=120,
        description="Filter articles by exact publisher name (case-insensitive).",
    ),
    limit: int = Query(default=20, ge=1, le=100, description="Page size (1-100)."),
    offset: int = Query(default=0, ge=0, description="Pagination offset (>= 0)."),
    db_path: Path = Depends(get_database_path),
) -> NewsListResponse:
    """Retrieve persisted news articles from SQLite `news_articles`."""
    cleaned_symbol = _clean_optional_filter(symbol, "symbol")
    cleaned_q = _clean_optional_filter(q, "q")
    cleaned_publisher = _clean_optional_filter(publisher, "publisher")

    try:
        result = query_news_articles(
            db_path=db_path,
            symbol=cleaned_symbol,
            q=cleaned_q,
            publisher=cleaned_publisher,
            limit=limit,
            offset=offset,
        )
    except sqlite3.Error as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to retrieve news articles from the database.",
        ) from exc

    return NewsListResponse(
        total=result.total,
        limit=result.limit,
        offset=result.offset,
        items=[
            NewsArticleResponse(
                id=item.id,
                company_id=item.company_id,
                company_name=item.company_name,
                company_symbol=item.company_symbol,
                headline=item.headline,
                publisher=item.publisher,
                content=item.content,
                article_url=item.article_url,
                published_at=item.published_at,
                collected_at=item.collected_at,
            )
            for item in result.items
        ],
    )
