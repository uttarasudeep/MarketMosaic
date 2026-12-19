"""API routes for explainable misinformation-risk analysis and historical queries."""

from __future__ import annotations

from pathlib import Path
import sqlite3

from fastapi import APIRouter, Depends, HTTPException, Path as PathParam, Query, status

from app.config import settings
from app.schemas.risk import (
    RiskAssessmentResponse,
    RiskFactorResponse,
    RiskHistoryResponse,
    RiskListResponse,
    RiskRecordResponse,
)
from app.services.misinformation_risk import RiskFactorResult, assess_article_risk
from app.services.risk_persistence import (
    JoinedRiskRecord,
    PersistedRiskAssessment,
    get_risk_history,
    persist_risk_assessment,
    query_risk_assessments,
)

router = APIRouter(prefix="/api/risk", tags=["Risk"])


def get_database_path() -> Path:
    """Return the configured SQLite database path (overridable in tests)."""
    return settings.database_path


def _clean_optional_text(value: str | None, field_name: str) -> str | None:
    """Trim optional query parameters and reject whitespace-only strings."""
    if value is None:
        return None
    cleaned = value.strip()
    if not cleaned:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Query parameter '{field_name}' must not be blank when provided.",
        )
    return cleaned


def _factor_to_response(factor: RiskFactorResult) -> RiskFactorResponse:
    return RiskFactorResponse(
        name=factor.name,
        label=factor.label,
        status=factor.status,  # type: ignore[arg-type]
        score=factor.score,
        weight=factor.weight,
        effective_weight=factor.effective_weight,
        weighted_contribution=factor.weighted_contribution,
        evidence=dict(factor.evidence),
        reason=factor.reason,
        unavailable_reason=factor.unavailable_reason,
    )


def _to_assessment_response(record: PersistedRiskAssessment) -> RiskAssessmentResponse:
    return RiskAssessmentResponse(
        id=record.id,
        article_id=record.article_id,
        risk_score=record.risk_score,
        risk_level=record.risk_level,  # type: ignore[arg-type]
        coverage_ratio=record.coverage_ratio,
        min_coverage_threshold=record.min_coverage_threshold,
        is_sufficient_coverage=record.is_sufficient_coverage,
        indicators_evaluated=record.indicators_evaluated,
        indicators_unavailable=record.indicators_unavailable,
        evaluated_indicator_names=list(record.evaluated_indicator_names),
        risk_factors=[_factor_to_response(f) for f in record.risk_factors],
        explanation=record.explanation,
        methodology_note=record.methodology_note,
        assessed_at=record.assessed_at,
    )


def _to_joined_response(record: JoinedRiskRecord) -> RiskRecordResponse:
    return RiskRecordResponse(
        id=record.id,
        article_id=record.article_id,
        risk_score=record.risk_score,
        risk_level=record.risk_level,  # type: ignore[arg-type]
        coverage_ratio=record.coverage_ratio,
        min_coverage_threshold=record.min_coverage_threshold,
        is_sufficient_coverage=record.is_sufficient_coverage,
        indicators_evaluated=record.indicators_evaluated,
        indicators_unavailable=record.indicators_unavailable,
        evaluated_indicator_names=list(record.evaluated_indicator_names),
        risk_factors=[_factor_to_response(f) for f in record.risk_factors],
        explanation=record.explanation,
        methodology_note=record.methodology_note,
        assessed_at=record.assessed_at,
        headline=record.headline,
        article_url=record.article_url,
        publisher=record.publisher,
        published_at=record.published_at,
        company_id=record.company_id,
        company_symbol=record.company_symbol,
        company_name=record.company_name,
    )


@router.post(
    "/analyse/{article_id}",
    response_model=RiskAssessmentResponse,
    status_code=status.HTTP_200_OK,
    summary="Compute and persist explainable misinformation-risk assessment",
    description=(
        "Evaluates an existing persisted news article across deterministic "
        "heuristic indicators using stored sentiment and aligned stock data, "
        "appends a new historical assessment to SQLite risk_assessments, and "
        "returns the persisted result with coverage details."
    ),
)
def analyse_article_risk_endpoint(
    article_id: int = PathParam(..., ge=1, description="ID of the persisted news article."),
    data_type: str | None = Query(
        default=None,
        description="Optional stock_data timeliness tier ('historical', 'delayed', or 'live').",
    ),
    data_source: str | None = Query(
        default=None,
        description="Optional stock_data source name when multiple sources exist.",
    ),
    db_path: Path = Depends(get_database_path),
) -> RiskAssessmentResponse:
    """Assess an article's misinformation-risk signals and persist assessment history."""
    cleaned_type = _clean_optional_text(data_type, "data_type")
    cleaned_source = _clean_optional_text(data_source, "data_source")

    assess_kwargs: dict[str, object] = {}
    if cleaned_type is not None:
        assess_kwargs["data_type"] = cleaned_type
    if cleaned_source is not None:
        assess_kwargs["data_source"] = cleaned_source

    try:
        computed = assess_article_risk(
            article_id=article_id,
            db_path=db_path,
            **assess_kwargs,  # type: ignore[arg-type]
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
    except sqlite3.Error as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="A database error occurred while computing the risk assessment.",
        ) from exc

    try:
        persisted = persist_risk_assessment(computed, db_path=db_path)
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
            detail="A database error occurred while persisting the risk assessment.",
        ) from exc

    return _to_assessment_response(persisted)


@router.get(
    "/article/{article_id}",
    response_model=RiskHistoryResponse,
    status_code=status.HTTP_200_OK,
    summary="Get risk assessment history for an article",
    description=(
        "Retrieve all persisted misinformation-risk assessments for a single "
        "news article, ordered newest first."
    ),
)
def get_article_risk_history_endpoint(
    article_id: int = PathParam(..., ge=1, description="ID of the persisted news article."),
    db_path: Path = Depends(get_database_path),
) -> RiskHistoryResponse:
    """Return chronological risk assessment history (newest first) for an article."""
    try:
        history = get_risk_history(article_id=article_id, db_path=db_path)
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
            detail="A database error occurred while retrieving risk assessment history.",
        ) from exc

    items = [_to_assessment_response(record) for record in history]
    return RiskHistoryResponse(
        article_id=article_id,
        total=len(items),
        items=items,
    )


@router.get(
    "",
    response_model=RiskListResponse,
    status_code=status.HTTP_200_OK,
    summary="List persisted risk assessments",
    description=(
        "Retrieve paginated misinformation-risk assessments joined with article "
        "and company metadata, supporting filtering by company symbol, risk level, "
        "score range, and text search."
    ),
)
def list_risk_assessments_endpoint(
    symbol: str | None = Query(
        default=None,
        min_length=1,
        max_length=20,
        description="Optional NSE/BSE company ticker symbol filter.",
    ),
    risk_level: str | None = Query(
        default=None,
        min_length=1,
        max_length=32,
        description="Filter by risk level (Low, Moderate, High, Critical, Insufficient Data).",
    ),
    min_score: float | None = Query(
        default=None,
        ge=0.0,
        le=100.0,
        description="Minimum numeric risk score filter (0-100).",
    ),
    max_score: float | None = Query(
        default=None,
        ge=0.0,
        le=100.0,
        description="Maximum numeric risk score filter (0-100).",
    ),
    q: str | None = Query(
        default=None,
        min_length=1,
        max_length=200,
        description="Case-insensitive search across headline, explanation, and company.",
    ),
    limit: int = Query(
        default=20,
        ge=1,
        le=100,
        description="Maximum number of risk assessments to return (1-100).",
    ),
    offset: int = Query(
        default=0,
        ge=0,
        description="Pagination offset.",
    ),
    db_path: Path = Depends(get_database_path),
) -> RiskListResponse:
    """List persisted risk assessments with filters and pagination."""
    cleaned_symbol = _clean_optional_text(symbol, "symbol")
    cleaned_level = _clean_optional_text(risk_level, "risk_level")
    cleaned_q = _clean_optional_text(q, "q")

    try:
        result = query_risk_assessments(
            db_path=db_path,
            symbol=cleaned_symbol,
            risk_level=cleaned_level,
            min_score=min_score,
            max_score=max_score,
            q=cleaned_q,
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
            detail="A database error occurred while querying risk assessments.",
        ) from exc

    return RiskListResponse(
        total=result.total,
        limit=result.limit,
        offset=result.offset,
        items=[_to_joined_response(item) for item in result.items],
    )
