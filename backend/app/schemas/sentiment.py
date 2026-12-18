"""Pydantic response schemas for MarketMosaic sentiment analysis endpoints."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

SentimentLabel = Literal["positive", "negative", "neutral"]


class SentimentResultResponse(BaseModel):
    """Persisted FinBERT sentiment analysis record for a single article."""

    id: int = Field(..., ge=1)
    article_id: int = Field(..., ge=1)
    positive_score: float = Field(..., ge=0.0, le=1.0)
    negative_score: float = Field(..., ge=0.0, le=1.0)
    neutral_score: float = Field(..., ge=0.0, le=1.0)
    predicted_sentiment: SentimentLabel
    model_name: str = Field(..., min_length=1)
    analysed_at: str = Field(..., min_length=1)


class SentimentRecordResponse(SentimentResultResponse):
    """Historical sentiment record enriched with article and company metadata."""

    headline: str = Field(..., min_length=1)
    company_id: int | None = None
    company_symbol: str | None = None
    company_name: str | None = None


class SentimentHistoryResponse(BaseModel):
    """Chronological sentiment analysis history for a single news article."""

    article_id: int = Field(..., ge=1)
    total: int = Field(..., ge=0)
    items: list[SentimentResultResponse]


class SentimentListResponse(BaseModel):
    """Paginated list of persisted sentiment analyses joined with article metadata."""

    total: int = Field(..., ge=0)
    limit: int = Field(..., ge=1)
    offset: int = Field(..., ge=0)
    items: list[SentimentRecordResponse]
