"""Controlled multi-company news ingestion orchestration for MarketMosaic.

Coordinates:
    SQLite tracked companies -> Company-specific GNews queries ->
    GNewsProviderClient (rate-limited, sequential) ->
    Pure preprocessing & validation -> URL-deduplicated SQLite persistence.

Note:
    The standard GNews free tier has a 12-hour article delay, 100 requests/day,
    1 request/second, and up to 10 articles/request. Ingestion is triggered
    explicitly on demand rather than on dashboard page refreshes.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
import time

from app.services.gnews_provider import (
    DEFAULT_FREE_TIER_MAX_RESULTS,
    MAX_QUERY_LENGTH,
    GNewsArticle,
    GNewsAuthenticationError,
    GNewsConfigurationError,
    GNewsProviderClient,
    GNewsProviderError,
    GNewsRateLimitError,
    GNewsSearchParams,
)
from app.services.news_persistence import (
    TrackedCompany,
    load_tracked_companies,
    persist_news_articles,
)
from app.services.news_preprocessing import preprocess_articles

DEFAULT_REQUEST_INTERVAL_SECONDS: float = 1.05
DEFAULT_MAX_REQUESTS_PER_RUN: int = 8
MAX_ALLOWED_REQUESTS_PER_RUN: int = 20

# Curated, unambiguous queries for the 8 seeded NSE-listed Indian companies.
COMPANY_SEARCH_QUERIES: dict[str, str] = {
    "HDFCBANK": '"HDFC Bank" OR HDFCBANK',
    "ICICIBANK": '"ICICI Bank" OR ICICIBANK',
    "TCS": '"Tata Consultancy Services" OR "TCS"',
    "INFY": '"Infosys" OR INFY',
    "RELIANCE": '"Reliance Industries"',
    "TATAMOTORS": '"Tata Motors" OR TATAMOTORS',
    "ITC": '"ITC Limited" OR "ITC Ltd"',
    "SUNPHARMA": '"Sun Pharma" OR "Sun Pharmaceutical"',
}


@dataclass(frozen=True)
class CompanyIngestionStatus:
    """Outcome of retrieving and preprocessing news for a single tracked company."""

    company_id: int
    symbol: str
    company_name: str
    query: str
    status: str  # "ok", "skipped", or "failed"
    fetched_count: int = 0
    valid_count: int = 0
    rejected_count: int = 0
    error: str | None = None
    error_code: int | None = None
    error_type: str | None = None


@dataclass(frozen=True)
class NewsIngestionSummary:
    """Aggregate statistics returned by `ingest_company_news`."""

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
    company_results: tuple[CompanyIngestionStatus, ...]


def build_company_search_query(company: TrackedCompany) -> str:
    """Build an unambiguous GNews query string for a tracked NSE/BSE company."""
    symbol = company.symbol.strip().upper()
    if symbol in COMPANY_SEARCH_QUERIES:
        return COMPANY_SEARCH_QUERIES[symbol]

    fallback = f'"{company.name.strip()}" OR {symbol}'
    if len(fallback) <= MAX_QUERY_LENGTH:
        return fallback
    return company.name.strip()[:MAX_QUERY_LENGTH]


def _gnews_article_to_mapping(article: GNewsArticle) -> dict[str, str | None]:
    """Convert a provider-layer GNewsArticle into a plain dict for preprocessing."""
    return {
        "title": article.title,
        "url": article.url,
        "description": article.description,
        "content": article.content,
        "publisher": article.source_name,
        "publishedAt": article.published_at,
    }


def ingest_company_news(
    *,
    db_path: Path | None = None,
    symbol: str | None = None,
    provider_client: GNewsProviderClient | None = None,
    max_articles_per_company: int = DEFAULT_FREE_TIER_MAX_RESULTS,
    lang: str = "en",
    country: str = "in",
    request_interval_seconds: float = DEFAULT_REQUEST_INTERVAL_SECONDS,
    max_requests_per_run: int = DEFAULT_MAX_REQUESTS_PER_RUN,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> NewsIngestionSummary:
    """Run a controlled, rate-limited GNews ingestion pass for tracked companies.

    Raises:
        LookupError: When `symbol` is provided but does not match any company in SQLite.
        ValueError: When run limits or parameters are invalid.
        GNewsConfigurationError: When `GNEWS_API_KEY` is missing or blank.
    """
    if not (1 <= max_articles_per_company <= DEFAULT_FREE_TIER_MAX_RESULTS):
        raise ValueError(
            f"max_articles_per_company must be between 1 and {DEFAULT_FREE_TIER_MAX_RESULTS} "
            "to respect GNews free-tier limits."
        )
    if not (1 <= max_requests_per_run <= MAX_ALLOWED_REQUESTS_PER_RUN):
        raise ValueError(
            f"max_requests_per_run must be between 1 and {MAX_ALLOWED_REQUESTS_PER_RUN}."
        )
    if request_interval_seconds < 0:
        raise ValueError("request_interval_seconds must be non-negative.")

    companies = load_tracked_companies(db_path=db_path, symbol=symbol)
    if symbol is not None and symbol.strip() and not companies:
        raise LookupError(f"Company with symbol '{symbol.strip().upper()}' was not found.")

    client = provider_client or GNewsProviderClient()
    collected_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    company_statuses: list[CompanyIngestionStatus] = []

    total_fetched = 0
    total_valid = 0
    total_rejected = 0
    total_inserted = 0
    total_duplicates_skipped = 0
    total_failed = 0
    companies_queried = 0
    companies_succeeded = 0
    companies_failed = 0
    halt_reason: tuple[str, int | None, str] | None = None

    for idx, company in enumerate(companies):
        query = build_company_search_query(company)

        if halt_reason is not None:
            reason_msg, reason_code, reason_type = halt_reason
            company_statuses.append(
                CompanyIngestionStatus(
                    company_id=company.id,
                    symbol=company.symbol,
                    company_name=company.name,
                    query=query,
                    status="skipped",
                    error=f"Skipped due to earlier provider halt: {reason_msg}",
                    error_code=reason_code,
                    error_type=reason_type,
                )
            )
            continue

        if companies_queried >= max_requests_per_run:
            company_statuses.append(
                CompanyIngestionStatus(
                    company_id=company.id,
                    symbol=company.symbol,
                    company_name=company.name,
                    query=query,
                    status="skipped",
                    error=f"Skipped because max_requests_per_run ({max_requests_per_run}) was reached.",
                    error_type="budget_cap",
                )
            )
            continue

        if idx > 0 and request_interval_seconds > 0:
            sleep_fn(request_interval_seconds)

        companies_queried += 1
        try:
            search_params = GNewsSearchParams(
                q=query,
                lang=lang,
                country=country,
                max_results=max_articles_per_company,
                sortby="publishedAt",
            )
            response = client.search_articles(search_params)
        except GNewsConfigurationError:
            raise
        except GNewsAuthenticationError as exc:
            companies_failed += 1
            halt_reason = (str(exc), exc.status_code, "authentication")
            company_statuses.append(
                CompanyIngestionStatus(
                    company_id=company.id,
                    symbol=company.symbol,
                    company_name=company.name,
                    query=query,
                    status="failed",
                    error=str(exc),
                    error_code=exc.status_code,
                    error_type="authentication",
                )
            )
            continue
        except GNewsRateLimitError as exc:
            companies_failed += 1
            halt_reason = (str(exc), exc.status_code, "rate_limit")
            company_statuses.append(
                CompanyIngestionStatus(
                    company_id=company.id,
                    symbol=company.symbol,
                    company_name=company.name,
                    query=query,
                    status="failed",
                    error=str(exc),
                    error_code=exc.status_code,
                    error_type="rate_limit",
                )
            )
            continue
        except GNewsProviderError as exc:
            companies_failed += 1
            company_statuses.append(
                CompanyIngestionStatus(
                    company_id=company.id,
                    symbol=company.symbol,
                    company_name=company.name,
                    query=query,
                    status="failed",
                    error=str(exc),
                    error_code=exc.status_code,
                    error_type="provider_request",
                )
            )
            continue

        raw_mappings = [_gnews_article_to_mapping(item) for item in response.articles]
        preprocessed = preprocess_articles(
            raw_mappings,
            company_id=company.id,
            company_symbol=company.symbol,
        )

        # Persist each company's valid articles immediately so earlier successes
        # remain committed even if a later company fails or the client disconnects.
        if preprocessed.valid_articles:
            company_persistence = persist_news_articles(
                preprocessed.valid_articles,
                db_path=db_path,
                collected_at=collected_at,
            )
            total_inserted += company_persistence.inserted_count
            total_duplicates_skipped += company_persistence.duplicates_skipped_count
            total_failed += company_persistence.failed_count

        total_fetched += len(response.articles)
        total_valid += preprocessed.valid_count
        total_rejected += preprocessed.rejected_count
        companies_succeeded += 1

        company_statuses.append(
            CompanyIngestionStatus(
                company_id=company.id,
                symbol=company.symbol,
                company_name=company.name,
                query=query,
                status="ok",
                fetched_count=len(response.articles),
                valid_count=preprocessed.valid_count,
                rejected_count=preprocessed.rejected_count,
            )
        )

    return NewsIngestionSummary(
        total_fetched=total_fetched,
        total_valid=total_valid,
        total_rejected=total_rejected,
        total_inserted=total_inserted,
        total_duplicates_skipped=total_duplicates_skipped,
        total_failed=total_failed,
        companies_queried=companies_queried,
        companies_succeeded=companies_succeeded,
        companies_failed=companies_failed,
        collected_at=collected_at,
        company_results=tuple(company_statuses),
    )
