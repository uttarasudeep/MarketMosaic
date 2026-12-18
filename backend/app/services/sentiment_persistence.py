"""Raw sqlite3 persistence and query helpers for `sentiment_results`.

Preserves full sentiment analysis history: every call to
`persist_sentiment_result` inserts a new row into `sentiment_results` without
overwriting earlier analyses.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
from pathlib import Path
import sqlite3

from app.database import get_connection
from app.services.sentiment_analysis import SentimentResult

VALID_SENTIMENT_LABELS: frozenset[str] = frozenset({"positive", "negative", "neutral"})
SCORE_SUM_TOLERANCE: float = 1e-4

SELECT_ARTICLE_EXISTS_SQL = """
SELECT id
FROM news_articles
WHERE id = ?;
"""

INSERT_SENTIMENT_RESULT_SQL = """
INSERT INTO sentiment_results (
    article_id,
    model_name,
    positive_score,
    negative_score,
    neutral_score,
    predicted_sentiment
) VALUES (?, ?, ?, ?, ?, ?);
"""

SELECT_SENTIMENT_BY_ID_SQL = """
SELECT
    id,
    article_id,
    model_name,
    positive_score,
    negative_score,
    neutral_score,
    predicted_sentiment,
    analysed_at
FROM sentiment_results
WHERE id = ?;
"""

SELECT_SENTIMENT_HISTORY_SQL = """
SELECT
    id,
    article_id,
    model_name,
    positive_score,
    negative_score,
    neutral_score,
    predicted_sentiment,
    analysed_at
FROM sentiment_results
WHERE article_id = ?
ORDER BY analysed_at DESC, id DESC;
"""


@dataclass(frozen=True)
class PersistedSentimentResult:
    """Immutable representation of a persisted row in `sentiment_results`."""

    id: int
    article_id: int
    positive_score: float
    negative_score: float
    neutral_score: float
    predicted_sentiment: str
    model_name: str
    analysed_at: str


@dataclass(frozen=True)
class JoinedSentimentRecord:
    """Historical sentiment record joined with `news_articles` and `companies`."""

    id: int
    article_id: int
    headline: str
    company_id: int | None
    company_symbol: str | None
    company_name: str | None
    positive_score: float
    negative_score: float
    neutral_score: float
    predicted_sentiment: str
    model_name: str
    analysed_at: str


@dataclass(frozen=True)
class SentimentQueryResult:
    """Paginated result set from `query_sentiment_results`."""

    total: int
    limit: int
    offset: int
    items: tuple[JoinedSentimentRecord, ...]


def _validate_article_id(article_id: int) -> int:
    """Ensure article_id is a positive integer (rejecting booleans)."""
    if isinstance(article_id, bool) or not isinstance(article_id, int) or article_id <= 0:
        raise ValueError(f"article_id must be a positive integer, got {article_id!r}.")
    return article_id


def _validate_score(value: object, field_name: str) -> float:
    """Ensure a sentiment score is a finite float in [0.0, 1.0]."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{field_name} must be a numeric value, got {value!r}.")
    score = float(value)
    if not math.isfinite(score) or score < 0.0 or score > 1.0:
        raise ValueError(
            f"{field_name} must be a finite number between 0 and 1, got {value!r}."
        )
    return score


def _validate_sentiment_result(
    result: object,
) -> tuple[float, float, float, str, str]:
    """Validate SentimentResult fields before opening a database connection."""
    if not isinstance(result, SentimentResult):
        raise ValueError("result must be an instance of SentimentResult.")

    positive = _validate_score(result.positive_score, "positive_score")
    negative = _validate_score(result.negative_score, "negative_score")
    neutral = _validate_score(result.neutral_score, "neutral_score")

    total = positive + negative + neutral
    if not math.isclose(total, 1.0, rel_tol=0.0, abs_tol=SCORE_SUM_TOLERANCE):
        raise ValueError(
            f"Sentiment scores must sum to approximately 1.0, got {total:.6f}."
        )

    if not isinstance(result.predicted_sentiment, str):
        raise ValueError("predicted_sentiment must be a string.")
    label = result.predicted_sentiment.strip().lower()
    if label not in VALID_SENTIMENT_LABELS:
        allowed = ", ".join(sorted(VALID_SENTIMENT_LABELS))
        raise ValueError(
            f"predicted_sentiment must be one of ({allowed}), "
            f"got {result.predicted_sentiment!r}."
        )

    if not isinstance(result.model_name, str) or not result.model_name.strip():
        raise ValueError("model_name must be a non-empty string.")
    model_name = result.model_name.strip()

    return positive, negative, neutral, label, model_name


def _row_to_persisted_sentiment(row: sqlite3.Row) -> PersistedSentimentResult:
    """Map a `sentiment_results` sqlite3.Row to PersistedSentimentResult."""
    return PersistedSentimentResult(
        id=int(row["id"]),
        article_id=int(row["article_id"]),
        positive_score=float(row["positive_score"]),
        negative_score=float(row["negative_score"]),
        neutral_score=float(row["neutral_score"]),
        predicted_sentiment=str(row["predicted_sentiment"]),
        model_name=str(row["model_name"]),
        analysed_at=str(row["analysed_at"]),
    )


def persist_sentiment_result(
    article_id: int,
    result: SentimentResult,
    db_path: Path | None = None,
) -> PersistedSentimentResult:
    """Persist a FinBERT `SentimentResult` for an existing `news_articles` row.

    Raises:
        ValueError: If `article_id` is not a positive integer or `result` is not
            a `SentimentResult` instance.
        LookupError: If `article_id` does not exist in `news_articles`.
        sqlite3.Error: On unexpected database errors (with transaction rollback).
    """
    validated_article_id = _validate_article_id(article_id)
    positive, negative, neutral, label, model_name = _validate_sentiment_result(result)

    conn = get_connection(db_path)
    try:
        cursor = conn.cursor()
        article_row = cursor.execute(
            SELECT_ARTICLE_EXISTS_SQL, (validated_article_id,)
        ).fetchone()
        if article_row is None:
            raise LookupError(
                f"News article with id {validated_article_id} does not exist."
            )

        cursor.execute(
            INSERT_SENTIMENT_RESULT_SQL,
            (
                validated_article_id,
                model_name,
                positive,
                negative,
                neutral,
                label,
            ),
        )
        inserted_id = cursor.lastrowid
        inserted_row = cursor.execute(
            SELECT_SENTIMENT_BY_ID_SQL, (inserted_id,)
        ).fetchone()
        if inserted_row is None:
            raise RuntimeError(
                f"Inserted sentiment result (id={inserted_id}) could not be reloaded."
            )
        conn.commit()
        return _row_to_persisted_sentiment(inserted_row)
    except sqlite3.Error:
        conn.rollback()
        raise
    finally:
        conn.close()


def get_sentiment_history(
    article_id: int,
    db_path: Path | None = None,
) -> tuple[PersistedSentimentResult, ...]:
    """Return all sentiment analyses for an article, ordered newest first.

    Raises:
        ValueError: If `article_id` is not a positive integer.
        LookupError: If `article_id` does not exist in `news_articles`.
    """
    validated_article_id = _validate_article_id(article_id)
    conn = get_connection(db_path)
    try:
        cursor = conn.cursor()
        article_row = cursor.execute(
            SELECT_ARTICLE_EXISTS_SQL, (validated_article_id,)
        ).fetchone()
        if article_row is None:
            raise LookupError(
                f"News article with id {validated_article_id} does not exist."
            )

        rows = cursor.execute(
            SELECT_SENTIMENT_HISTORY_SQL, (validated_article_id,)
        ).fetchall()
        return tuple(_row_to_persisted_sentiment(row) for row in rows)
    finally:
        conn.close()


def query_sentiment_results(
    db_path: Path | None = None,
    symbol: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> SentimentQueryResult:
    """Query historical sentiment analyses joined with `news_articles` and `companies`.

    Optionally filters by company ticker `symbol` (case-insensitive) and returns
    paginated results ordered newest first.
    """
    if isinstance(limit, bool) or not isinstance(limit, int) or limit <= 0:
        raise ValueError(f"limit must be a positive integer, got {limit!r}.")
    if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
        raise ValueError(f"offset must be a non-negative integer, got {offset!r}.")

    where_clauses: list[str] = []
    params: list[str | int] = []

    if symbol is not None and symbol.strip():
        where_clauses.append("UPPER(c.symbol) = UPPER(?)")
        params.append(symbol.strip())

    where_sql = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""

    count_sql = f"""
    SELECT COUNT(*) AS total
    FROM sentiment_results s
    INNER JOIN news_articles n ON s.article_id = n.id
    LEFT JOIN companies c ON n.company_id = c.id
    {where_sql};
    """

    select_sql = f"""
    SELECT
        s.id,
        s.article_id,
        n.headline,
        n.company_id,
        c.symbol AS company_symbol,
        c.name AS company_name,
        s.positive_score,
        s.negative_score,
        s.neutral_score,
        s.predicted_sentiment,
        s.model_name,
        s.analysed_at
    FROM sentiment_results s
    INNER JOIN news_articles n ON s.article_id = n.id
    LEFT JOIN companies c ON n.company_id = c.id
    {where_sql}
    ORDER BY s.analysed_at DESC, s.id DESC
    LIMIT ? OFFSET ?;
    """

    conn = get_connection(db_path)
    try:
        cursor = conn.cursor()
        total_row = cursor.execute(count_sql, tuple(params)).fetchone()
        total = int(total_row["total"]) if total_row is not None else 0

        rows = cursor.execute(select_sql, (*params, limit, offset)).fetchall()
        items = tuple(
            JoinedSentimentRecord(
                id=int(row["id"]),
                article_id=int(row["article_id"]),
                headline=str(row["headline"]),
                company_id=(
                    int(row["company_id"]) if row["company_id"] is not None else None
                ),
                company_symbol=(
                    str(row["company_symbol"])
                    if row["company_symbol"] is not None
                    else None
                ),
                company_name=(
                    str(row["company_name"])
                    if row["company_name"] is not None
                    else None
                ),
                positive_score=float(row["positive_score"]),
                negative_score=float(row["negative_score"]),
                neutral_score=float(row["neutral_score"]),
                predicted_sentiment=str(row["predicted_sentiment"]),
                model_name=str(row["model_name"]),
                analysed_at=str(row["analysed_at"]),
            )
            for row in rows
        )
        return SentimentQueryResult(
            total=total,
            limit=limit,
            offset=offset,
            items=items,
        )
    finally:
        conn.close()
