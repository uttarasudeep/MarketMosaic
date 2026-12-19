"""Pydantic response schemas for MarketMosaic explainable misinformation-risk endpoints."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

RiskLevelLiteral = Literal[
    "Low",
    "Moderate",
    "High",
    "Critical",
    "Insufficient Data",
]
RiskFactorStatusLiteral = Literal["normal", "suspicious", "unavailable"]


class RiskFactorResponse(BaseModel):
    """Detailed evaluation output for one misinformation-risk indicator."""

    name: str = Field(..., min_length=1)
    label: str = Field(..., min_length=1)
    status: RiskFactorStatusLiteral
    score: float | None = Field(default=None, ge=0.0, le=100.0)
    weight: float = Field(..., ge=0.0, le=1.0)
    effective_weight: float = Field(..., ge=0.0, le=1.0)
    weighted_contribution: float | None = Field(default=None, ge=0.0, le=100.0)
    evidence: dict[str, Any]
    reason: str = Field(..., min_length=1)
    unavailable_reason: str | None = None


class RiskAssessmentResponse(BaseModel):
    """Persisted explainable misinformation-risk assessment for a single article."""

    id: int = Field(..., ge=1)
    article_id: int = Field(..., ge=1)
    risk_score: float | None = Field(default=None, ge=0.0, le=100.0)
    risk_level: RiskLevelLiteral
    coverage_ratio: float = Field(..., ge=0.0, le=1.0)
    min_coverage_threshold: float = Field(..., gt=0.0, le=1.0)
    is_sufficient_coverage: bool
    indicators_evaluated: int = Field(..., ge=0)
    indicators_unavailable: int = Field(..., ge=0)
    evaluated_indicator_names: list[str]
    risk_factors: list[RiskFactorResponse]
    explanation: str = Field(..., min_length=1)
    methodology_note: str = Field(..., min_length=1)
    assessed_at: str = Field(..., min_length=1)


class RiskRecordResponse(RiskAssessmentResponse):
    """Historical risk assessment enriched with article and company metadata."""

    headline: str = Field(..., min_length=1)
    article_url: str = Field(..., min_length=1)
    publisher: str | None = None
    published_at: str | None = None
    company_id: int | None = None
    company_symbol: str | None = None
    company_name: str | None = None


class RiskHistoryResponse(BaseModel):
    """Chronological risk assessment history for a single news article."""

    article_id: int = Field(..., ge=1)
    total: int = Field(..., ge=0)
    items: list[RiskAssessmentResponse]


class RiskListResponse(BaseModel):
    """Paginated list of persisted risk assessments joined with article metadata."""

    total: int = Field(..., ge=0)
    limit: int = Field(..., ge=1)
    offset: int = Field(..., ge=0)
    items: list[RiskRecordResponse]
