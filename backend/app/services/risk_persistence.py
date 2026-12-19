"""Raw sqlite3 persistence and query helpers for `risk_assessments`.

Preserves full misinformation-risk assessment history: every call to
`persist_risk_assessment` appends a new row into `risk_assessments` rather than
overwriting earlier evaluations.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
import math
from pathlib import Path
import sqlite3
from typing import Any

from app.database import get_connection
from app.services.misinformation_risk import (
    DEFAULT_MIN_COVERAGE_THRESHOLD,
    METHODOLOGY_NOTE,
    RiskAssessmentResult,
    RiskFactorResult,
)

VALID_RISK_LEVELS: tuple[str, ...] = (
    "Low",
    "Moderate",
    "High",
    "Critical",
    "Insufficient Data",
)
_RISK_LEVEL_CANONICAL: dict[str, str] = {
    level.lower(): level for level in VALID_RISK_LEVELS
}

SELECT_ARTICLE_EXISTS_SQL = """
SELECT id
FROM news_articles
WHERE id = ?;
"""

INSERT_RISK_ASSESSMENT_SQL = """
INSERT INTO risk_assessments (
    article_id,
    risk_score,
    risk_level,
    risk_factors,
    explanation,
    assessed_at
) VALUES (?, ?, ?, ?, ?, ?);
"""

SELECT_RISK_BY_ID_SQL = """
SELECT
    id,
    article_id,
    risk_score,
    risk_level,
    risk_factors,
    explanation,
    assessed_at
FROM risk_assessments
WHERE id = ?;
"""

SELECT_RISK_HISTORY_SQL = """
SELECT
    id,
    article_id,
    risk_score,
    risk_level,
    risk_factors,
    explanation,
    assessed_at
FROM risk_assessments
WHERE article_id = ?
ORDER BY assessed_at DESC, id DESC;
"""


@dataclass(frozen=True)
class PersistedRiskAssessment:
    """Immutable representation of a persisted row in `risk_assessments`."""

    id: int
    article_id: int
    risk_score: float | None
    risk_level: str
    coverage_ratio: float
    min_coverage_threshold: float
    is_sufficient_coverage: bool
    indicators_evaluated: int
    indicators_unavailable: int
    evaluated_indicator_names: tuple[str, ...]
    risk_factors: tuple[RiskFactorResult, ...]
    explanation: str
    methodology_note: str
    assessed_at: str


@dataclass(frozen=True)
class JoinedRiskRecord:
    """Persisted risk assessment enriched with `news_articles` and `companies` metadata."""

    id: int
    article_id: int
    headline: str
    article_url: str
    publisher: str | None
    published_at: str | None
    company_id: int | None
    company_symbol: str | None
    company_name: str | None
    risk_score: float | None
    risk_level: str
    coverage_ratio: float
    min_coverage_threshold: float
    is_sufficient_coverage: bool
    indicators_evaluated: int
    indicators_unavailable: int
    evaluated_indicator_names: tuple[str, ...]
    risk_factors: tuple[RiskFactorResult, ...]
    explanation: str
    methodology_note: str
    assessed_at: str


@dataclass(frozen=True)
class RiskQueryResult:
    """Paginated result set from `query_risk_assessments`."""

    total: int
    limit: int
    offset: int
    items: tuple[JoinedRiskRecord, ...]


def _validate_article_id(article_id: object) -> int:
    if isinstance(article_id, bool) or not isinstance(article_id, int) or article_id <= 0:
        raise ValueError(f"article_id must be a positive integer, got {article_id!r}.")
    return article_id


def _validate_score_bound(value: object, field_name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{field_name} must be a numeric value, got {value!r}.")
    numeric = float(value)
    if not math.isfinite(numeric) or numeric < 0.0 or numeric > 100.0:
        raise ValueError(
            f"{field_name} must be a finite number between 0 and 100, got {value!r}."
        )
    return numeric


def normalize_risk_level_filter(raw_level: str) -> str:
    """Normalize and validate a risk_level filter value."""
    if not isinstance(raw_level, str) or not raw_level.strip():
        raise ValueError("risk_level must not be blank when provided.")
    canonical = _RISK_LEVEL_CANONICAL.get(raw_level.strip().lower())
    if canonical is None:
        allowed = ", ".join(VALID_RISK_LEVELS)
        raise ValueError(f"Invalid risk_level '{raw_level}'. Must be one of: {allowed}.")
    return canonical


def _escape_like_pattern(term: str) -> str:
    """Escape SQLite LIKE wildcards so user search terms match literally."""
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def serialize_risk_factors(result: RiskAssessmentResult) -> str:
    """Serialize `RiskAssessmentResult` indicators and coverage metadata to JSON."""
    payload = {
        "coverage_ratio": result.coverage_ratio,
        "min_coverage_threshold": result.min_coverage_threshold,
        "is_sufficient_coverage": result.is_sufficient_coverage,
        "indicators_evaluated": result.indicators_evaluated,
        "indicators_unavailable": result.indicators_unavailable,
        "evaluated_indicator_names": list(result.evaluated_indicator_names),
        "methodology_note": result.methodology_note,
        "factors": [factor.to_dict() for factor in result.risk_factors],
    }
    return json.dumps(payload, separators=(",", ":"), sort_keys=True)


def _deserialize_factor(raw_factor: Any) -> RiskFactorResult:
    if not isinstance(raw_factor, dict):
        raise ValueError("Serialized risk factor entry must be a JSON object.")

    raw_score = raw_factor.get("score")
    score = float(raw_score) if raw_score is not None else None
    raw_contrib = raw_factor.get("weighted_contribution")
    contrib = float(raw_contrib) if raw_contrib is not None else None
    evidence = raw_factor.get("evidence")

    return RiskFactorResult(
        name=str(raw_factor["name"]),
        label=str(raw_factor.get("label") or raw_factor["name"]),
        status=str(raw_factor["status"]),
        score=score,
        weight=float(raw_factor.get("weight", 0.0)),
        effective_weight=float(raw_factor.get("effective_weight", 0.0)),
        weighted_contribution=contrib,
        evidence=dict(evidence) if isinstance(evidence, dict) else {},
        reason=str(raw_factor.get("reason", "")),
        unavailable_reason=(
            str(raw_factor["unavailable_reason"])
            if raw_factor.get("unavailable_reason") is not None
            else None
        ),
    )


def deserialize_risk_factors(raw_json: str | None) -> dict[str, Any]:
    """Deserialize stored `risk_factors` JSON back into typed factors and coverage metadata."""
    if not raw_json or not raw_json.strip():
        return {
            "coverage_ratio": 0.0,
            "min_coverage_threshold": DEFAULT_MIN_COVERAGE_THRESHOLD,
            "is_sufficient_coverage": False,
            "indicators_evaluated": 0,
            "indicators_unavailable": 0,
            "evaluated_indicator_names": (),
            "methodology_note": METHODOLOGY_NOTE,
            "factors": (),
        }

    parsed = json.loads(raw_json)
    if isinstance(parsed, list):
        factors = tuple(_deserialize_factor(item) for item in parsed)
        evaluated = [f for f in factors if f.status in {"normal", "suspicious"}]
        unavailable = [f for f in factors if f.status == "unavailable"]
        coverage = round(sum(f.weight for f in evaluated), 4)
        return {
            "coverage_ratio": coverage,
            "min_coverage_threshold": DEFAULT_MIN_COVERAGE_THRESHOLD,
            "is_sufficient_coverage": coverage >= DEFAULT_MIN_COVERAGE_THRESHOLD,
            "indicators_evaluated": len(evaluated),
            "indicators_unavailable": len(unavailable),
            "evaluated_indicator_names": tuple(f.name for f in evaluated),
            "methodology_note": METHODOLOGY_NOTE,
            "factors": factors,
        }

    if not isinstance(parsed, dict):
        raise ValueError("Stored risk_factors JSON must be an object or array.")

    raw_factors = parsed.get("factors", [])
    if not isinstance(raw_factors, list):
        raise ValueError("Stored risk_factors 'factors' field must be a list.")

    factors = tuple(_deserialize_factor(item) for item in raw_factors)
    evaluated_names = tuple(
        str(name) for name in parsed.get("evaluated_indicator_names", [])
    )
    return {
        "coverage_ratio": float(parsed.get("coverage_ratio", 0.0)),
        "min_coverage_threshold": float(
            parsed.get("min_coverage_threshold", DEFAULT_MIN_COVERAGE_THRESHOLD)
        ),
        "is_sufficient_coverage": bool(parsed.get("is_sufficient_coverage", False)),
        "indicators_evaluated": int(parsed.get("indicators_evaluated", len(evaluated_names))),
        "indicators_unavailable": int(
            parsed.get(
                "indicators_unavailable",
                sum(1 for f in factors if f.status == "unavailable"),
            )
        ),
        "evaluated_indicator_names": evaluated_names,
        "methodology_note": str(parsed.get("methodology_note") or METHODOLOGY_NOTE),
        "factors": factors,
    }


def _validate_assessment_result(
    result: object,
) -> tuple[int, float | None, str, str, str, str]:
    """Validate `RiskAssessmentResult` fields before opening a database connection."""
    if not isinstance(result, RiskAssessmentResult):
        raise ValueError("result must be an instance of RiskAssessmentResult.")

    article_id = _validate_article_id(result.article_id)
    risk_score = (
        _validate_score_bound(result.risk_score, "risk_score")
        if result.risk_score is not None
        else None
    )
    risk_level = normalize_risk_level_filter(result.risk_level)

    if not isinstance(result.explanation, str) or not result.explanation.strip():
        raise ValueError("explanation must be a non-empty string.")
    explanation = result.explanation.strip()

    if not isinstance(result.assessed_at, str) or not result.assessed_at.strip():
        raise ValueError("assessed_at must be a non-empty string.")
    assessed_at = result.assessed_at.strip()

    factors_json = serialize_risk_factors(result)
    return article_id, risk_score, risk_level, factors_json, explanation, assessed_at


def _row_to_persisted_assessment(row: sqlite3.Row) -> PersistedRiskAssessment:
    meta = deserialize_risk_factors(row["risk_factors"])
    return PersistedRiskAssessment(
        id=int(row["id"]),
        article_id=int(row["article_id"]),
        risk_score=float(row["risk_score"]) if row["risk_score"] is not None else None,
        risk_level=str(row["risk_level"]),
        coverage_ratio=meta["coverage_ratio"],
        min_coverage_threshold=meta["min_coverage_threshold"],
        is_sufficient_coverage=meta["is_sufficient_coverage"],
        indicators_evaluated=meta["indicators_evaluated"],
        indicators_unavailable=meta["indicators_unavailable"],
        evaluated_indicator_names=meta["evaluated_indicator_names"],
        risk_factors=meta["factors"],
        explanation=str(row["explanation"]),
        methodology_note=meta["methodology_note"],
        assessed_at=str(row["assessed_at"]),
    )


def _row_to_joined_record(row: sqlite3.Row) -> JoinedRiskRecord:
    meta = deserialize_risk_factors(row["risk_factors"])
    return JoinedRiskRecord(
        id=int(row["id"]),
        article_id=int(row["article_id"]),
        headline=str(row["headline"]),
        article_url=str(row["article_url"]),
        publisher=str(row["publisher"]) if row["publisher"] is not None else None,
        published_at=str(row["published_at"]) if row["published_at"] is not None else None,
        company_id=int(row["company_id"]) if row["company_id"] is not None else None,
        company_symbol=(
            str(row["company_symbol"]) if row["company_symbol"] is not None else None
        ),
        company_name=str(row["company_name"]) if row["company_name"] is not None else None,
        risk_score=float(row["risk_score"]) if row["risk_score"] is not None else None,
        risk_level=str(row["risk_level"]),
        coverage_ratio=meta["coverage_ratio"],
        min_coverage_threshold=meta["min_coverage_threshold"],
        is_sufficient_coverage=meta["is_sufficient_coverage"],
        indicators_evaluated=meta["indicators_evaluated"],
        indicators_unavailable=meta["indicators_unavailable"],
        evaluated_indicator_names=meta["evaluated_indicator_names"],
        risk_factors=meta["factors"],
        explanation=str(row["explanation"]),
        methodology_note=meta["methodology_note"],
        assessed_at=str(row["assessed_at"]),
    )


def persist_risk_assessment(
    result: RiskAssessmentResult,
    db_path: Path | None = None,
) -> PersistedRiskAssessment:
    """Append a `RiskAssessmentResult` into `risk_assessments` for an existing article.

    Raises:
        ValueError: If `result` is invalid or fails validation.
        LookupError: If `result.article_id` does not exist in `news_articles`.
        sqlite3.Error: On unexpected database failures (with transaction rollback).
    """
    (
        article_id,
        risk_score,
        risk_level,
        factors_json,
        explanation,
        assessed_at,
    ) = _validate_assessment_result(result)

    conn = get_connection(db_path)
    try:
        cursor = conn.cursor()
        article_row = cursor.execute(
            SELECT_ARTICLE_EXISTS_SQL, (article_id,)
        ).fetchone()
        if article_row is None:
            raise LookupError(f"News article with id {article_id} does not exist.")

        cursor.execute(
            INSERT_RISK_ASSESSMENT_SQL,
            (
                article_id,
                risk_score,
                risk_level,
                factors_json,
                explanation,
                assessed_at,
            ),
        )
        inserted_id = cursor.lastrowid
        inserted_row = cursor.execute(
            SELECT_RISK_BY_ID_SQL, (inserted_id,)
        ).fetchone()
        if inserted_row is None:
            raise RuntimeError(
                f"Inserted risk assessment (id={inserted_id}) could not be reloaded."
            )
        conn.commit()
        return _row_to_persisted_assessment(inserted_row)
    except sqlite3.Error:
        conn.rollback()
        raise
    finally:
        conn.close()


def get_risk_history(
    article_id: int,
    db_path: Path | None = None,
) -> tuple[PersistedRiskAssessment, ...]:
    """Return all risk assessments for an article, ordered newest-first.

    Raises:
        ValueError: If `article_id` is not a positive integer.
        LookupError: If `article_id` does not exist in `news_articles`.
    """
    validated_id = _validate_article_id(article_id)
    conn = get_connection(db_path)
    try:
        cursor = conn.cursor()
        article_row = cursor.execute(
            SELECT_ARTICLE_EXISTS_SQL, (validated_id,)
        ).fetchone()
        if article_row is None:
            raise LookupError(f"News article with id {validated_id} does not exist.")

        rows = cursor.execute(SELECT_RISK_HISTORY_SQL, (validated_id,)).fetchall()
        return tuple(_row_to_persisted_assessment(row) for row in rows)
    finally:
        conn.close()


def query_risk_assessments(
    db_path: Path | None = None,
    symbol: str | None = None,
    risk_level: str | None = None,
    min_score: float | None = None,
    max_score: float | None = None,
    q: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> RiskQueryResult:
    """Query `risk_assessments` joined with `news_articles` and `companies`."""
    if isinstance(limit, bool) or not isinstance(limit, int) or limit <= 0:
        raise ValueError(f"limit must be a positive integer, got {limit!r}.")
    if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
        raise ValueError(f"offset must be a non-negative integer, got {offset!r}.")

    validated_min = (
        _validate_score_bound(min_score, "min_score")
        if min_score is not None
        else None
    )
    validated_max = (
        _validate_score_bound(max_score, "max_score")
        if max_score is not None
        else None
    )
    if (
        validated_min is not None
        and validated_max is not None
        and validated_min > validated_max
    ):
        raise ValueError("min_score cannot be greater than max_score.")

    where_clauses: list[str] = []
    params: list[str | float | int] = []

    if symbol is not None and symbol.strip():
        where_clauses.append("UPPER(c.symbol) = UPPER(?)")
        params.append(symbol.strip())

    if risk_level is not None and risk_level.strip():
        canonical_level = normalize_risk_level_filter(risk_level)
        where_clauses.append("r.risk_level = ?")
        params.append(canonical_level)

    if validated_min is not None:
        where_clauses.append("r.risk_score IS NOT NULL AND r.risk_score >= ?")
        params.append(validated_min)

    if validated_max is not None:
        where_clauses.append("r.risk_score IS NOT NULL AND r.risk_score <= ?")
        params.append(validated_max)

    if q is not None and q.strip():
        escaped = _escape_like_pattern(q.strip())
        pattern = f"%{escaped}%"
        where_clauses.append(
            "(n.headline LIKE ? ESCAPE '\\' "
            "OR COALESCE(r.explanation, '') LIKE ? ESCAPE '\\' "
            "OR COALESCE(c.name, '') LIKE ? ESCAPE '\\' "
            "OR COALESCE(c.symbol, '') LIKE ? ESCAPE '\\')"
        )
        params.extend([pattern, pattern, pattern, pattern])

    where_sql = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""

    count_sql = f"""
    SELECT COUNT(*) AS total
    FROM risk_assessments r
    INNER JOIN news_articles n ON r.article_id = n.id
    LEFT JOIN companies c ON n.company_id = c.id
    {where_sql};
    """

    select_sql = f"""
    SELECT
        r.id,
        r.article_id,
        n.headline,
        n.article_url,
        n.publisher,
        n.published_at,
        n.company_id,
        c.symbol AS company_symbol,
        c.name AS company_name,
        r.risk_score,
        r.risk_level,
        r.risk_factors,
        r.explanation,
        r.assessed_at
    FROM risk_assessments r
    INNER JOIN news_articles n ON r.article_id = n.id
    LEFT JOIN companies c ON n.company_id = c.id
    {where_sql}
    ORDER BY r.assessed_at DESC, r.id DESC
    LIMIT ? OFFSET ?;
    """

    conn = get_connection(db_path)
    try:
        cursor = conn.cursor()
        total_row = cursor.execute(count_sql, tuple(params)).fetchone()
        total = int(total_row["total"]) if total_row is not None else 0

        rows = cursor.execute(select_sql, (*params, limit, offset)).fetchall()
        items = tuple(_row_to_joined_record(row) for row in rows)
        return RiskQueryResult(total=total, limit=limit, offset=offset, items=items)
    finally:
        conn.close()
