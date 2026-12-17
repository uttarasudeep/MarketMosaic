"""Raw sqlite3 persistence, URL deduplication, and query helpers for `news_articles`.

Deterministic company association strategy:
    1. Validated articles are processed in deterministic company order
       (`companies.id ASC`).
    2. Within a single batch, the first valid article for an `article_url`
       claims the initial `company_id` association; subsequent appearances of
       that same `article_url` in the batch are skipped as duplicates.
    3. When an `article_url` already exists in `news_articles`, no duplicate row
       is created. Existing non-empty metadata (`headline`, `content`,
       `publisher`, `published_at`, `company_id`) is preserved and never
       overwritten with null or blank values; only missing (`NULL`/blank) fields
       may be backfilled from the incoming record.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
import sqlite3

from app.database import get_connection
from app.services.news_preprocessing import ValidatedNewsArticle

SELECT_COMPANIES_SQL = """
SELECT id, name, symbol, exchange, sector
FROM companies
ORDER BY id ASC;
"""

SELECT_COMPANY_BY_SYMBOL_SQL = """
SELECT id, name, symbol, exchange, sector
FROM companies
WHERE UPPER(symbol) = UPPER(?);
"""

SELECT_EXISTING_ARTICLE_BY_URL_SQL = """
SELECT id, company_id, headline, content, publisher, published_at
FROM news_articles
WHERE article_url = ?;
"""

INSERT_NEWS_ARTICLE_SQL = """
INSERT INTO news_articles (
    company_id,
    headline,
    content,
    publisher,
    article_url,
    published_at,
    collected_at
) VALUES (?, ?, ?, ?, ?, ?, ?);
"""

UPDATE_MISSING_METADATA_SQL = """
UPDATE news_articles
SET
    company_id = ?,
    content = ?,
    publisher = ?,
    published_at = ?
WHERE id = ?;
"""


@dataclass(frozen=True)
class TrackedCompany:
    """Company metadata loaded dynamically from the SQLite `companies` table."""

    id: int
    name: str
    symbol: str
    exchange: str
    sector: str | None = None


@dataclass(frozen=True)
class NewsPersistenceFailure:
    """Details for a validated article that failed company lookup or persistence."""

    article_url: str
    company_symbol: str | None
    reason: str


@dataclass(frozen=True)
class NewsPersistenceResult:
    """Summary of a batch SQLite persistence run."""

    total_received: int
    inserted_count: int
    duplicates_skipped_count: int
    failed_count: int
    collected_at: str
    failures: tuple[NewsPersistenceFailure, ...] = ()


@dataclass(frozen=True)
class PersistedNewsRecord:
    """Joined `news_articles` + `companies` record returned for API queries."""

    id: int
    company_id: int | None
    company_name: str | None
    company_symbol: str | None
    headline: str
    publisher: str | None
    content: str | None
    article_url: str
    published_at: str | None
    collected_at: str | None


@dataclass(frozen=True)
class NewsQueryResult:
    """Paginated result set from `query_news_articles`."""

    total: int
    limit: int
    offset: int
    items: tuple[PersistedNewsRecord, ...]


def _utc_now_iso() -> str:
    """Return the current UTC timestamp formatted as ISO-8601 (`Z`)."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _is_non_empty_text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _escape_like_pattern(term: str) -> str:
    """Escape SQLite LIKE wildcard characters so user search strings match literally."""
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def load_tracked_companies(
    db_path: Path | None = None,
    symbol: str | None = None,
) -> list[TrackedCompany]:
    """Load tracked companies ordered by ID, optionally filtered by ticker symbol."""
    conn = get_connection(db_path)
    try:
        cursor = conn.cursor()
        if symbol is not None and symbol.strip():
            rows = cursor.execute(
                SELECT_COMPANY_BY_SYMBOL_SQL, (symbol.strip().upper(),)
            ).fetchall()
        else:
            rows = cursor.execute(SELECT_COMPANIES_SQL).fetchall()
        return [
            TrackedCompany(
                id=int(row["id"]),
                name=str(row["name"]),
                symbol=str(row["symbol"]),
                exchange=str(row["exchange"]),
                sector=str(row["sector"]) if row["sector"] is not None else None,
            )
            for row in rows
        ]
    finally:
        conn.close()


def _resolve_company_id(
    article: ValidatedNewsArticle,
    symbol_to_id: dict[str, int],
    valid_ids: set[int],
) -> int:
    """Resolve and validate the target company ID against the SQLite registry."""
    if article.company_symbol:
        resolved = symbol_to_id.get(article.company_symbol.upper())
        if resolved is None:
            raise ValueError(
                f"Unknown company symbol '{article.company_symbol}': not found in companies table."
            )
        if article.company_id is not None and article.company_id != resolved:
            raise ValueError(
                f"Company ID {article.company_id} does not match symbol '{article.company_symbol}'."
            )
        return resolved

    if article.company_id is not None:
        if article.company_id not in valid_ids:
            raise ValueError(
                f"Unknown company_id {article.company_id}: not found in companies table."
            )
        return article.company_id

    raise ValueError("Article is missing both company_symbol and company_id.")


def persist_news_articles(
    articles: Sequence[ValidatedNewsArticle],
    db_path: Path | None = None,
    collected_at: str | None = None,
) -> NewsPersistenceResult:
    """Persist validated articles into SQLite `news_articles` with URL deduplication.

    Executes within a single transaction and rolls back on unexpected SQLite errors.
    """
    collection_ts = collected_at or _utc_now_iso()
    inserted_count = 0
    duplicates_skipped_count = 0
    failed_count = 0
    failures: list[NewsPersistenceFailure] = []
    seen_batch_urls: set[str] = set()

    conn = get_connection(db_path)
    try:
        cursor = conn.cursor()
        company_rows = cursor.execute(SELECT_COMPANIES_SQL).fetchall()
        symbol_to_id = {str(row["symbol"]).upper(): int(row["id"]) for row in company_rows}
        valid_ids = set(symbol_to_id.values())

        for article in articles:
            try:
                resolved_company_id = _resolve_company_id(article, symbol_to_id, valid_ids)
            except ValueError as exc:
                failed_count += 1
                failures.append(
                    NewsPersistenceFailure(
                        article_url=article.article_url,
                        company_symbol=article.company_symbol,
                        reason=str(exc),
                    )
                )
                continue

            if article.article_url in seen_batch_urls:
                duplicates_skipped_count += 1
                continue
            seen_batch_urls.add(article.article_url)

            existing = cursor.execute(
                SELECT_EXISTING_ARTICLE_BY_URL_SQL,
                (article.article_url,),
            ).fetchone()

            if existing is not None:
                duplicates_skipped_count += 1
                # Preserve all existing non-empty fields; only backfill missing metadata.
                new_company_id = (
                    existing["company_id"]
                    if existing["company_id"] is not None
                    else resolved_company_id
                )
                new_content = (
                    existing["content"]
                    if _is_non_empty_text(existing["content"])
                    else article.stored_content
                )
                new_publisher = (
                    existing["publisher"]
                    if _is_non_empty_text(existing["publisher"])
                    else article.publisher
                )
                new_published_at = (
                    existing["published_at"]
                    if _is_non_empty_text(existing["published_at"])
                    else article.published_at
                )

                if (
                    new_company_id != existing["company_id"]
                    or new_content != existing["content"]
                    or new_publisher != existing["publisher"]
                    or new_published_at != existing["published_at"]
                ):
                    cursor.execute(
                        UPDATE_MISSING_METADATA_SQL,
                        (
                            new_company_id,
                            new_content,
                            new_publisher,
                            new_published_at,
                            int(existing["id"]),
                        ),
                    )
                continue

            cursor.execute(
                INSERT_NEWS_ARTICLE_SQL,
                (
                    resolved_company_id,
                    article.headline,
                    article.stored_content,
                    article.publisher,
                    article.article_url,
                    article.published_at,
                    collection_ts,
                ),
            )
            inserted_count += 1

        conn.commit()
        return NewsPersistenceResult(
            total_received=len(articles),
            inserted_count=inserted_count,
            duplicates_skipped_count=duplicates_skipped_count,
            failed_count=failed_count,
            collected_at=collection_ts,
            failures=tuple(failures),
        )
    except sqlite3.Error:
        conn.rollback()
        raise
    finally:
        conn.close()


def query_news_articles(
    db_path: Path | None = None,
    symbol: str | None = None,
    q: str | None = None,
    publisher: str | None = None,
    limit: int = 20,
    offset: int = 0,
) -> NewsQueryResult:
    """Query persisted `news_articles` joined with `companies` using parameterized SQL."""
    where_clauses: list[str] = []
    params: list[str | int] = []

    if symbol is not None and symbol.strip():
        where_clauses.append("UPPER(c.symbol) = UPPER(?)")
        params.append(symbol.strip())

    if q is not None and q.strip():
        escaped = _escape_like_pattern(q.strip())
        pattern = f"%{escaped}%"
        where_clauses.append(
            "(n.headline LIKE ? ESCAPE '\\' OR COALESCE(n.content, '') LIKE ? ESCAPE '\\')"
        )
        params.extend([pattern, pattern])

    if publisher is not None and publisher.strip():
        where_clauses.append("LOWER(COALESCE(n.publisher, '')) = LOWER(?)")
        params.append(publisher.strip())

    where_sql = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""

    count_sql = f"""
    SELECT COUNT(*) AS total
    FROM news_articles n
    LEFT JOIN companies c ON n.company_id = c.id
    {where_sql};
    """

    select_sql = f"""
    SELECT
        n.id,
        n.company_id,
        c.name AS company_name,
        c.symbol AS company_symbol,
        n.headline,
        n.publisher,
        n.content,
        n.article_url,
        n.published_at,
        n.collected_at
    FROM news_articles n
    LEFT JOIN companies c ON n.company_id = c.id
    {where_sql}
    ORDER BY COALESCE(n.published_at, n.collected_at) DESC, n.id DESC
    LIMIT ? OFFSET ?;
    """

    conn = get_connection(db_path)
    try:
        cursor = conn.cursor()
        total_row = cursor.execute(count_sql, tuple(params)).fetchone()
        total = int(total_row["total"]) if total_row is not None else 0

        rows = cursor.execute(select_sql, (*params, limit, offset)).fetchall()
        items = tuple(
            PersistedNewsRecord(
                id=int(row["id"]),
                company_id=int(row["company_id"]) if row["company_id"] is not None else None,
                company_name=str(row["company_name"]) if row["company_name"] is not None else None,
                company_symbol=(
                    str(row["company_symbol"]) if row["company_symbol"] is not None else None
                ),
                headline=str(row["headline"]),
                publisher=str(row["publisher"]) if row["publisher"] is not None else None,
                content=str(row["content"]) if row["content"] is not None else None,
                article_url=str(row["article_url"]),
                published_at=(
                    str(row["published_at"]) if row["published_at"] is not None else None
                ),
                collected_at=(
                    str(row["collected_at"]) if row["collected_at"] is not None else None
                ),
            )
            for row in rows
        )
        return NewsQueryResult(total=total, limit=limit, offset=offset, items=items)
    finally:
        conn.close()
