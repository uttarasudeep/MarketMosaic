"""API routes for FinBERT sentiment analysis and historical sentiment queries."""

from __future__ import annotations

from pathlib import Path
import sqlite3
import threading

from fastapi import APIRouter, Depends, HTTPException, Path as PathParam, Query, status

from app.config import settings
from app.database import get_connection
from app.schemas.sentiment import (
    SentimentHistoryResponse,
    SentimentListResponse,
    SentimentRecordResponse,
    SentimentResultResponse,
)
from app.services.sentiment_analysis import FinBERTSentimentAnalyzer
from app.services.sentiment_persistence import (
    PersistedSentimentResult,
    get_sentiment_history,
    persist_sentiment_result,
    query_sentiment_results,
)

SELECT_ARTICLE_TEXT_SQL = """
SELECT headline, content
FROM news_articles
WHERE id = ?;
"""

router = APIRouter(prefix="/api/sentiment", tags=["Sentiment"])

_analyzer_lock = threading.Lock()
_default_analyzer: FinBERTSentimentAnalyzer | None = None


def get_database_path() -> Path:
    """Return the configured SQLite database path (overridable in tests)."""
    return settings.database_path


def get_sentiment_analyzer() -> FinBERTSentimentAnalyzer:
    """Lazily instantiate and reuse the FinBERT analyzer without loading at import."""
    global _default_analyzer
    if _default_analyzer is None:
        with _analyzer_lock:
            if _default_analyzer is None:
                _default_analyzer = FinBERTSentimentAnalyzer()
    return _default_analyzer


def _clean_optional_symbol(symbol: str | None) -> str | None:
    """Trim and uppercase an optional company symbol filter, rejecting blanks."""
    if symbol is None:
        return None
    cleaned = symbol.strip().upper()
    if not cleaned:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Query parameter 'symbol' must not be blank when provided.",
        )
    return cleaned


def _fetch_article_text(article_id: int, db_path: Path) -> tuple[str, str | None]:
    """Load an article's headline and optional content by ID using parameterized SQL."""
    conn = get_connection(db_path)
    try:
        row = conn.execute(SELECT_ARTICLE_TEXT_SQL, (article_id,)).fetchone()
        if row is None:
            raise LookupError(f"News article with id {article_id} was not found.")
        headline = str(row["headline"])
        content = str(row["content"]) if row["content"] is not None else None
        return headline, content
    finally:
        conn.close()


def _to_result_response(record: PersistedSentimentResult) -> SentimentResultResponse:
    """Convert a PersistedSentimentResult dataclass to SentimentResultResponse."""
    return SentimentResultResponse(
        id=record.id,
        article_id=record.article_id,
        positive_score=record.positive_score,
        negative_score=record.negative_score,
        neutral_score=record.neutral_score,
        predicted_sentiment=record.predicted_sentiment,  # type: ignore[arg-type]
        model_name=record.model_name,
        analysed_at=record.analysed_at,
    )


@router.post(
    "/analyse/{article_id}",
    response_model=SentimentResultResponse,
    status_code=status.HTTP_200_OK,
    summary="Analyse sentiment for a persisted news article",
    description=(
        "Runs FinBERT sentiment analysis on a persisted news article's headline "
        "and available content, stores a new historical record in SQLite "
        "sentiment_results, and returns the persisted result. Sentiment scores "
        "measure financial tone and are not misinformation probabilities."
    ),
)
def analyse_article_sentiment(
    article_id: int = PathParam(..., ge=1, description="ID of the persisted news article."),
    db_path: Path = Depends(get_database_path),
    analyzer: FinBERTSentimentAnalyzer = Depends(get_sentiment_analyzer),
) -> SentimentResultResponse:
    """Analyse an article with FinBERT and persist a new historical sentiment row."""
    try:
        headline, content = _fetch_article_text(article_id, db_path)
    except LookupError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"News article with id {article_id} was not found.",
        ) from exc
    except sqlite3.Error as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="A database error occurred while retrieving the news article.",
        ) from exc

    try:
        sentiment = analyzer.analyze(headline=headline, content=content)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    except RuntimeError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Sentiment analysis model is currently unavailable or failed during inference.",
        ) from exc

    try:
        persisted = persist_sentiment_result(
            article_id=article_id,
            result=sentiment,
            db_path=db_path,
        )
    except LookupError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"News article with id {article_id} was not found.",
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    except (sqlite3.Error, RuntimeError) as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="A database error occurred while persisting the sentiment result.",
        ) from exc

    return _to_result_response(persisted)


@router.get(
    "/article/{article_id}/history",
    response_model=SentimentHistoryResponse,
    status_code=status.HTTP_200_OK,
    summary="Get sentiment analysis history for an article",
    description=(
        "Retrieve all persisted FinBERT sentiment analyses for a single news "
        "article, ordered newest first."
    ),
)
def get_article_sentiment_history(
    article_id: int = PathParam(..., ge=1, description="ID of the persisted news article."),
    db_path: Path = Depends(get_database_path),
) -> SentimentHistoryResponse:
    """Return chronological sentiment history (newest first) for an article."""
    try:
        history = get_sentiment_history(article_id=article_id, db_path=db_path)
    except LookupError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"News article with id {article_id} was not found.",
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    except sqlite3.Error as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="A database error occurred while retrieving sentiment history.",
        ) from exc

    items = [_to_result_response(record) for record in history]
    return SentimentHistoryResponse(
        article_id=article_id,
        total=len(items),
        items=items,
    )


@router.get(
    "",
    response_model=SentimentListResponse,
    status_code=status.HTTP_200_OK,
    summary="List persisted sentiment analysis results",
    description=(
        "Retrieve paginated sentiment analysis results joined with news article "
        "headlines and company metadata, optionally filtered by company ticker."
    ),
)
def list_sentiment_results(
    symbol: str | None = Query(
        default=None,
        min_length=1,
        max_length=20,
        description="Optional NSE/BSE company ticker symbol filter.",
    ),
    limit: int = Query(
        default=20,
        ge=1,
        le=100,
        description="Maximum number of sentiment records to return (1-100).",
    ),
    offset: int = Query(
        default=0,
        ge=0,
        description="Pagination offset.",
    ),
    db_path: Path = Depends(get_database_path),
) -> SentimentListResponse:
    """List historical sentiment results with optional company symbol filtering."""
    cleaned_symbol = _clean_optional_symbol(symbol)
    try:
        result = query_sentiment_results(
            db_path=db_path,
            symbol=cleaned_symbol,
            limit=limit,
            offset=offset,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    except sqlite3.Error as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="A database error occurred while querying sentiment results.",
        ) from exc

    return SentimentListResponse(
        total=result.total,
        limit=result.limit,
        offset=result.offset,
        items=[
            SentimentRecordResponse(
                id=item.id,
                article_id=item.article_id,
                positive_score=item.positive_score,
                negative_score=item.negative_score,
                neutral_score=item.neutral_score,
                predicted_sentiment=item.predicted_sentiment,  # type: ignore[arg-type]
                model_name=item.model_name,
                analysed_at=item.analysed_at,
                headline=item.headline,
                company_id=item.company_id,
                company_symbol=item.company_symbol,
                company_name=item.company_name,
            )
            for item in result.items
        ],
    )
