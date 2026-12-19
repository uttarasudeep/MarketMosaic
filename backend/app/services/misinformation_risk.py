"""Explainable misinformation-risk scoring engine for MarketMosaic.

This module computes deterministic, coverage-aware analytical risk signals for
persisted financial news articles by combining existing `news_articles`,
`sentiment_results`, and `stock_data` records from SQLite without modifying or
re-running FinBERT inference.

Important Analytical Safeguard:
    MarketMosaic is NOT a definitive fake-news classifier. Indicator weights,
    piecewise mappings, and classification thresholds are heuristic design
    choices used to surface unusual patterns for human verification—never
    scientifically calibrated probabilities of falsehood or misinformation.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, time, timezone
import math
from pathlib import Path
import re
import sqlite3
from typing import Any

from app.database import get_connection
from app.services.financial_analytics import (
    VALID_DATA_TYPES,
    StockObservation,
    _fetch_observations,
    _resolve_data_source,
    deduplicate_observations_by_date,
    normalize_timestamp_ist,
)
from app.services.news_preprocessing import (
    normalize_published_at,
    validate_article_url,
)

# ---------------------------------------------------------------------------
# Heuristic Weights, Thresholds, and Alignment Constants
# ---------------------------------------------------------------------------

INDICATOR_WEIGHTS: dict[str, float] = {
    "extreme_sentiment": 0.25,
    "sentiment_price_divergence": 0.35,
    "source_metadata_completeness": 0.20,
    "duplicate_or_repeated_content": 0.20,
}
TOTAL_SCORABLE_WEIGHT: float = sum(INDICATOR_WEIGHTS.values())

DEFAULT_MIN_COVERAGE_THRESHOLD: float = 0.40  # 40% minimum scorable weight coverage

RISK_LEVEL_BANDS: tuple[tuple[float, str], ...] = (
    (25.0, "Low"),
    (50.0, "Moderate"),
    (75.0, "High"),
    (101.0, "Critical"),
)

# Extreme sentiment heuristic parameters
EXTREME_SENTIMENT_PIVOT: float = 0.65
EXTREME_SENTIMENT_SUSPICIOUS_THRESHOLD: float = 60.0

# Sentiment-price divergence alignment and scoring parameters
NSE_MARKET_CLOSE_IST: time = time(15, 30, 0)
MAX_PRE_WINDOW_DAYS: int = 7
MAX_POST_WINDOW_DAYS: int = 5
MIN_DIRECTIONAL_POLARITY: float = 0.25
NEGLIGIBLE_RETURN_PCT: float = 0.50
FULL_DIVERGENCE_RETURN_PCT: float = 4.00
DIVERGENCE_SUSPICIOUS_THRESHOLD: float = 50.0
DEFAULT_DATA_TYPE_PRIORITY: tuple[str, ...] = ("historical", "delayed", "live")

# Metadata completeness penalties
MISSING_PUBLISHER_PENALTY: float = 35.0
MISSING_OR_INVALID_PUBLISHED_AT_PENALTY: float = 25.0
INVALID_ARTICLE_URL_PENALTY: float = 25.0
MISSING_CONTENT_PENALTY: float = 15.0
METADATA_SUSPICIOUS_THRESHOLD: float = 50.0

# Repeated / duplicate content parameters
MIN_JACCARD_TOKENS: int = 5
JACCARD_SIMILARITY_THRESHOLD: float = 0.60
EXACT_DUPLICATE_PENALTY_PER_MATCH: float = 40.0
DUPLICATE_SUSPICIOUS_THRESHOLD: float = 50.0

METHODOLOGY_NOTE: str = (
    "Weights, thresholds, and indicator mappings are heuristic design choices for "
    "analytical anomaly detection—not scientifically calibrated probabilities of "
    "misinformation. High scores warrant human verification rather than "
    "automated accusations."
)

_TOKEN_RE = re.compile(r"[a-z0-9]+")

SELECT_ARTICLE_BY_ID_SQL = """
SELECT
    id,
    company_id,
    headline,
    content,
    publisher,
    article_url,
    published_at,
    collected_at
FROM news_articles
WHERE id = ?;
"""

SELECT_LATEST_SENTIMENT_SQL = """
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
ORDER BY analysed_at DESC, id DESC
LIMIT 1;
"""

SELECT_COMPARISON_ARTICLES_SAME_COMPANY_SQL = """
SELECT id, headline, content, article_url
FROM news_articles
WHERE id != ? AND company_id = ?
ORDER BY id ASC;
"""

SELECT_COMPARISON_ARTICLES_ALL_SQL = """
SELECT id, headline, content, article_url
FROM news_articles
WHERE id != ?
ORDER BY id ASC;
"""


@dataclass(frozen=True)
class RiskFactorResult:
    """Detailed evaluation output for a single misinformation-risk indicator."""

    name: str
    label: str
    status: str  # "normal", "suspicious", or "unavailable"
    score: float | None
    weight: float
    effective_weight: float
    weighted_contribution: float | None
    evidence: dict[str, Any]
    reason: str
    unavailable_reason: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """Serialize this indicator to a JSON-compatible dictionary."""
        return {
            "name": self.name,
            "label": self.label,
            "status": self.status,
            "score": self.score,
            "weight": self.weight,
            "effective_weight": self.effective_weight,
            "weighted_contribution": self.weighted_contribution,
            "evidence": dict(self.evidence),
            "reason": self.reason,
            "unavailable_reason": self.unavailable_reason,
        }


@dataclass(frozen=True)
class RiskAssessmentResult:
    """Complete explainable risk assessment returned by `assess_article_risk`."""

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


def _validate_article_id(article_id: int) -> int:
    if isinstance(article_id, bool) or not isinstance(article_id, int) or article_id <= 0:
        raise ValueError(f"article_id must be a positive integer, got {article_id!r}.")
    return article_id


def _validate_coverage_threshold(threshold: float) -> float:
    if (
        isinstance(threshold, bool)
        or not isinstance(threshold, (int, float))
        or not math.isfinite(float(threshold))
        or not (0.0 < float(threshold) <= 1.0)
    ):
        raise ValueError(
            f"min_coverage_threshold must be a finite float in (0, 1], got {threshold!r}."
        )
    return float(threshold)


def classify_risk_level(
    risk_score: float | None,
    coverage_ratio: float,
    min_coverage_threshold: float = DEFAULT_MIN_COVERAGE_THRESHOLD,
) -> str:
    """Map numeric risk score and coverage ratio to a risk classification label.

    Articles whose evaluated indicator weight coverage falls below
    `min_coverage_threshold` (or with `risk_score is None`) are classified as
    `"Insufficient Data"` rather than being mislabeled as `"Low"` risk.
    """
    if risk_score is None or coverage_ratio < min_coverage_threshold:
        return "Insufficient Data"

    for upper_bound, label in RISK_LEVEL_BANDS:
        if risk_score < upper_bound:
            return label
    return "Critical"


def evaluate_extreme_sentiment(
    sentiment_row: sqlite3.Row | dict[str, Any] | None,
    weight: float = INDICATOR_WEIGHTS["extreme_sentiment"],
) -> RiskFactorResult:
    """Indicator A: Measure unusually concentrated positive/negative FinBERT tone.

    Formula:
        - polarity_strength = |positive_score - negative_score| in [0, 1]
        - non_neutrality    = clamp(1 - neutral_score, 0, 1)
        - raw_extremity     = polarity_strength * non_neutrality in [0, 1]
        - score (0..100):
            * 0 <= raw_extremity <= 0.65: (raw_extremity / 0.65) * 25.0
            * 0.65 < raw_extremity <= 1.0: 25.0 + ((raw_extremity - 0.65) / 0.35) * 75.0

    Limitations:
        This threshold is a heuristic anomaly signal, NOT evidence of
        misinformation. Genuine earnings surprises, regulatory rulings, or
        macroeconomic shocks also yield high FinBERT polarity.
    """
    name = "extreme_sentiment"
    label = "Extreme Sentiment Polarity"

    if sentiment_row is None:
        return RiskFactorResult(
            name=name,
            label=label,
            status="unavailable",
            score=None,
            weight=weight,
            effective_weight=0.0,
            weighted_contribution=None,
            evidence={},
            reason="Indicator unavailable because no FinBERT sentiment record exists for this article.",
            unavailable_reason="No persisted sentiment_results record found for article.",
        )

    raw_pos = sentiment_row["positive_score"]
    raw_neg = sentiment_row["negative_score"]
    raw_neu = sentiment_row["neutral_score"]
    predicted = sentiment_row["predicted_sentiment"]

    if (
        raw_pos is None
        or raw_neg is None
        or raw_neu is None
        or not all(
            isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v))
            for v in (raw_pos, raw_neg, raw_neu)
        )
    ):
        return RiskFactorResult(
            name=name,
            label=label,
            status="unavailable",
            score=None,
            weight=weight,
            effective_weight=0.0,
            weighted_contribution=None,
            evidence={},
            reason="Indicator unavailable because persisted sentiment probabilities are incomplete.",
            unavailable_reason="Persisted sentiment_results row contains null or non-finite scores.",
        )

    pos = max(0.0, min(1.0, float(raw_pos)))
    neg = max(0.0, min(1.0, float(raw_neg)))
    neu = max(0.0, min(1.0, float(raw_neu)))

    polarity_strength = abs(pos - neg)
    non_neutrality = max(0.0, min(1.0, 1.0 - neu))
    raw_extremity = max(0.0, min(1.0, polarity_strength * non_neutrality))

    if raw_extremity <= EXTREME_SENTIMENT_PIVOT:
        score = round((raw_extremity / EXTREME_SENTIMENT_PIVOT) * 25.0, 2)
    else:
        score = round(
            25.0 + ((raw_extremity - EXTREME_SENTIMENT_PIVOT) / (1.0 - EXTREME_SENTIMENT_PIVOT)) * 75.0,
            2,
        )
    score = max(0.0, min(100.0, score))

    status = "suspicious" if score >= EXTREME_SENTIMENT_SUSPICIOUS_THRESHOLD else "normal"
    if status == "suspicious":
        reason = (
            f"Heuristic signal: concentrated '{predicted}' FinBERT polarity "
            f"(raw_extremity={raw_extremity:.3f} > {EXTREME_SENTIMENT_PIVOT:.2f} pivot, "
            f"score={score:.2f}). Extreme tone alone is not proof of misinformation."
        )
    else:
        reason = (
            f"Heuristic signal within normal bounds (raw_extremity={raw_extremity:.3f}, "
            f"score={score:.2f}, predicted='{predicted}')."
        )

    return RiskFactorResult(
        name=name,
        label=label,
        status=status,
        score=score,
        weight=weight,
        effective_weight=0.0,
        weighted_contribution=None,
        evidence={
            "positive_score": round(pos, 6),
            "negative_score": round(neg, 6),
            "neutral_score": round(neu, 6),
            "predicted_sentiment": str(predicted) if predicted is not None else None,
            "polarity_strength": round(polarity_strength, 6),
            "non_neutrality": round(non_neutrality, 6),
            "raw_extremity": round(raw_extremity, 6),
            "pivot": EXTREME_SENTIMENT_PIVOT,
        },
        reason=reason,
    )


def _select_aligned_stock_pair(
    observations: Sequence[StockObservation],
    published_at_ist: datetime,
) -> tuple[StockObservation, StockObservation, str] | tuple[None, None, str]:
    """Select temporally aligned (C_pre, C_post) closing-price observations in IST.

    Rules:
        - Market hours / pre-market on a recorded trading date (`pub_time <= 15:30 IST`):
          `C_pre` is the latest prior trading close within 7 calendar days;
          `C_post` is the close on `pub_date`.
        - After market close on a recorded trading date (`pub_time > 15:30 IST`):
          `C_pre` is the close on `pub_date`;
          `C_post` is the earliest subsequent trading close within 5 calendar days.
        - Non-trading date (weekend or NSE holiday):
          `C_pre` is the latest prior trading close within 7 calendar days;
          `C_post` is the earliest subsequent trading close within 5 calendar days.
    """
    valid_obs = sorted(
        (
            obs
            for obs in observations
            if obs.close_price is not None and obs.close_price > 0.0
        ),
        key=lambda obs: obs.market_date,
    )
    if not valid_obs:
        return None, None, "No stock_data rows with valid positive close_price found."

    by_date = {obs.market_date: obs for obs in valid_obs}
    pub_date = published_at_ist.date()
    pub_time = published_at_ist.time()

    def _latest_before(target_date) -> StockObservation | None:
        candidates = [
            obs
            for obs in valid_obs
            if obs.market_date < target_date
            and (target_date - obs.market_date).days <= MAX_PRE_WINDOW_DAYS
        ]
        return candidates[-1] if candidates else None

    def _earliest_after(target_date) -> StockObservation | None:
        candidates = [
            obs
            for obs in valid_obs
            if obs.market_date > target_date
            and (obs.market_date - target_date).days <= MAX_POST_WINDOW_DAYS
        ]
        return candidates[0] if candidates else None

    if pub_date in by_date:
        if pub_time <= NSE_MARKET_CLOSE_IST:
            pre_obs = _latest_before(pub_date)
            post_obs = by_date[pub_date]
            if pre_obs is None:
                return (
                    None,
                    None,
                    f"No pre-publication trading close found within {MAX_PRE_WINDOW_DAYS} days before {pub_date.isoformat()}.",
                )
            return pre_obs, post_obs, "trading_day_intraday_or_premarket"

        pre_obs = by_date[pub_date]
        post_obs = _earliest_after(pub_date)
        if post_obs is None:
            return (
                None,
                None,
                f"Article published after 15:30 IST on {pub_date.isoformat()}, but no subsequent trading close exists within {MAX_POST_WINDOW_DAYS} days.",
            )
        return pre_obs, post_obs, "trading_day_after_close"

    pre_obs = _latest_before(pub_date)
    post_obs = _earliest_after(pub_date)
    if pre_obs is None or post_obs is None:
        return (
            None,
            None,
            f"Non-trading publication date {pub_date.isoformat()} lacks aligned pre- ({MAX_PRE_WINDOW_DAYS}d) and post-publication ({MAX_POST_WINDOW_DAYS}d) trading closes.",
        )
    return pre_obs, post_obs, "non_trading_day_weekend_or_holiday"


def evaluate_sentiment_price_divergence(
    *,
    cursor: sqlite3.Cursor,
    company_id: int | None,
    published_at: str | None,
    sentiment_row: sqlite3.Row | dict[str, Any] | None,
    data_type: str | None = None,
    data_source: str | None = None,
    weight: float = INDICATOR_WEIGHTS["sentiment_price_divergence"],
) -> RiskFactorResult:
    """Indicator B: Compare directional FinBERT polarity vs aligned stock return.

    Reuses `financial_analytics.normalize_timestamp_ist`,
    `deduplicate_observations_by_date`, `_resolve_data_source`, and
    `_fetch_observations` to enforce consistent single-source IST alignment.
    Divergence is surfaced strictly as an anomaly signal—never proof of
    misinformation.
    """
    name = "sentiment_price_divergence"
    label = "Sentiment-Price Divergence"

    if company_id is None:
        return RiskFactorResult(
            name=name,
            label=label,
            status="unavailable",
            score=None,
            weight=weight,
            effective_weight=0.0,
            weighted_contribution=None,
            evidence={"company_id": None},
            reason="Indicator unavailable because the article is not linked to a tracked company.",
            unavailable_reason="Article company_id is NULL.",
        )

    if not published_at or not str(published_at).strip():
        return RiskFactorResult(
            name=name,
            label=label,
            status="unavailable",
            score=None,
            weight=weight,
            effective_weight=0.0,
            weighted_contribution=None,
            evidence={"company_id": company_id, "published_at": None},
            reason="Indicator unavailable because the article lacks a publication timestamp.",
            unavailable_reason="Article published_at is missing.",
        )

    try:
        normalized_pub = normalize_published_at(str(published_at))
        if normalized_pub is None:
            raise ValueError("Publication timestamp is blank.")
        pub_ist = normalize_timestamp_ist(normalized_pub)
    except ValueError as exc:
        return RiskFactorResult(
            name=name,
            label=label,
            status="unavailable",
            score=None,
            weight=weight,
            effective_weight=0.0,
            weighted_contribution=None,
            evidence={"company_id": company_id, "published_at": str(published_at)},
            reason="Indicator unavailable because publication timestamp could not be parsed.",
            unavailable_reason=str(exc),
        )

    if sentiment_row is None:
        return RiskFactorResult(
            name=name,
            label=label,
            status="unavailable",
            score=None,
            weight=weight,
            effective_weight=0.0,
            weighted_contribution=None,
            evidence={"company_id": company_id, "published_at_ist": pub_ist.isoformat()},
            reason="Indicator unavailable because FinBERT sentiment has not been evaluated for this article.",
            unavailable_reason="No persisted sentiment_results record found for article.",
        )

    raw_pos = sentiment_row["positive_score"]
    raw_neg = sentiment_row["negative_score"]
    predicted = str(sentiment_row["predicted_sentiment"] or "").strip().lower()
    if raw_pos is None or raw_neg is None:
        return RiskFactorResult(
            name=name,
            label=label,
            status="unavailable",
            score=None,
            weight=weight,
            effective_weight=0.0,
            weighted_contribution=None,
            evidence={"company_id": company_id, "published_at_ist": pub_ist.isoformat()},
            reason="Indicator unavailable because FinBERT polarity scores are incomplete.",
            unavailable_reason="positive_score or negative_score is NULL.",
        )

    # Resolve consistent data_type and single data_source
    candidate_types: tuple[str, ...]
    if data_type is not None:
        cleaned_type = data_type.strip().lower()
        if cleaned_type not in VALID_DATA_TYPES:
            allowed = ", ".join(sorted(VALID_DATA_TYPES))
            raise ValueError(f"Invalid data_type '{data_type}'. Must be one of: {allowed}.")
        candidate_types = (cleaned_type,)
    else:
        candidate_types = DEFAULT_DATA_TYPE_PRIORITY

    resolved_type: str | None = None
    resolved_source: str | None = None
    for dtype in candidate_types:
        try:
            source_candidate = _resolve_data_source(cursor, company_id, dtype, data_source)
        except ValueError as exc:
            return RiskFactorResult(
                name=name,
                label=label,
                status="unavailable",
                score=None,
                weight=weight,
                effective_weight=0.0,
                weighted_contribution=None,
                evidence={"company_id": company_id, "data_type": dtype},
                reason="Indicator unavailable because multiple market data sources exist without explicit selection.",
                unavailable_reason=str(exc),
            )
        if source_candidate is not None:
            resolved_type = dtype
            resolved_source = source_candidate
            break

    if resolved_type is None or resolved_source is None:
        return RiskFactorResult(
            name=name,
            label=label,
            status="unavailable",
            score=None,
            weight=weight,
            effective_weight=0.0,
            weighted_contribution=None,
            evidence={
                "company_id": company_id,
                "published_at_ist": pub_ist.isoformat(),
                "checked_data_types": list(candidate_types),
            },
            reason="Indicator unavailable because no historical or market stock_data records exist for this company.",
            unavailable_reason=f"No stock_data found for company_id={company_id}.",
        )

    raw_observations = _fetch_observations(cursor, company_id, resolved_type, resolved_source)
    dedup_observations, _ = deduplicate_observations_by_date(raw_observations)

    pre_obs, post_obs, alignment_info = _select_aligned_stock_pair(dedup_observations, pub_ist)
    if pre_obs is None or post_obs is None:
        return RiskFactorResult(
            name=name,
            label=label,
            status="unavailable",
            score=None,
            weight=weight,
            effective_weight=0.0,
            weighted_contribution=None,
            evidence={
                "company_id": company_id,
                "data_type": resolved_type,
                "data_source": resolved_source,
                "published_at_ist": pub_ist.isoformat(),
                "available_trading_dates": len(dedup_observations),
            },
            reason="Indicator unavailable because temporally aligned pre/post trading closes are missing.",
            unavailable_reason=alignment_info,
        )

    c_pre = float(pre_obs.close_price)  # guaranteed > 0 by _select_aligned_stock_pair
    c_post = float(post_obs.close_price)
    return_pct = ((c_post - c_pre) / c_pre) * 100.0
    polarity = float(raw_pos) - float(raw_neg)

    if predicted == "neutral" or abs(polarity) < MIN_DIRECTIONAL_POLARITY:
        score = 0.0
        status = "normal"
        reason = (
            f"Sentiment polarity ({polarity:+.3f}, predicted='{predicted}') is not strongly "
            "directional; divergence check reports normal (0.00)."
        )
    elif polarity * return_pct >= 0.0:
        score = 0.0
        status = "normal"
        reason = (
            f"Sentiment polarity ({polarity:+.3f}) and aligned stock return ({return_pct:+.2f}%) "
            "moved consistently or flat."
        )
    else:
        abs_ret = abs(return_pct)
        abs_pol = abs(polarity)
        if abs_ret <= NEGLIGIBLE_RETURN_PCT:
            score = round(abs_pol * 15.0, 2)
        else:
            excess_ratio = min(
                1.0,
                (abs_ret - NEGLIGIBLE_RETURN_PCT) / (FULL_DIVERGENCE_RETURN_PCT - NEGLIGIBLE_RETURN_PCT),
            )
            score = round(abs_pol * (15.0 + excess_ratio * 85.0), 2)
        score = max(0.0, min(100.0, score))
        status = "suspicious" if score >= DIVERGENCE_SUSPICIOUS_THRESHOLD else "normal"
        reason = (
            f"Sentiment ({polarity:+.3f}, '{predicted}') opposed aligned {resolved_source} "
            f"return ({return_pct:+.2f}% between {pre_obs.market_date.isoformat()} and "
            f"{post_obs.market_date.isoformat()}). Divergence prompts verification and does not "
            "prove misinformation."
        )

    return RiskFactorResult(
        name=name,
        label=label,
        status=status,
        score=score,
        weight=weight,
        effective_weight=0.0,
        weighted_contribution=None,
        evidence={
            "company_id": company_id,
            "data_type": resolved_type,
            "data_source": resolved_source,
            "alignment_case": alignment_info,
            "published_at_ist": pub_ist.isoformat(),
            "pre_market_date": pre_obs.market_date.isoformat(),
            "pre_close_price": c_pre,
            "post_market_date": post_obs.market_date.isoformat(),
            "post_close_price": c_post,
            "aligned_return_pct": round(return_pct, 4),
            "sentiment_polarity": round(polarity, 6),
            "predicted_sentiment": predicted,
        },
        reason=reason,
    )


def evaluate_source_metadata_completeness(
    article_row: sqlite3.Row | dict[str, Any],
    weight: float = INDICATOR_WEIGHTS["source_metadata_completeness"],
) -> RiskFactorResult:
    """Indicator C: Audit provenance completeness on nullable `news_articles` columns."""
    name = "source_metadata_completeness"
    label = "Source Metadata Completeness"

    publisher = article_row["publisher"]
    published_at = article_row["published_at"]
    article_url = article_row["article_url"]
    content = article_row["content"]

    has_publisher = isinstance(publisher, str) and bool(publisher.strip())
    has_content = isinstance(content, str) and bool(content.strip())

    has_valid_url = False
    url_issue: str | None = None
    try:
        validate_article_url(article_url)
        has_valid_url = True
    except ValueError as exc:
        url_issue = str(exc)

    has_valid_published_at = False
    published_issue: str | None = None
    try:
        normalized_ts = normalize_published_at(published_at)
        if normalized_ts is not None:
            has_valid_published_at = True
        else:
            published_issue = "Publication timestamp is missing."
    except ValueError as exc:
        published_issue = str(exc)

    missing_fields: list[str] = []
    penalty = 0.0
    if not has_publisher:
        missing_fields.append("publisher")
        penalty += MISSING_PUBLISHER_PENALTY
    if not has_valid_published_at:
        missing_fields.append("published_at")
        penalty += MISSING_OR_INVALID_PUBLISHED_AT_PENALTY
    if not has_valid_url:
        missing_fields.append("article_url")
        penalty += INVALID_ARTICLE_URL_PENALTY
    if not has_content:
        missing_fields.append("content")
        penalty += MISSING_CONTENT_PENALTY

    score = round(min(100.0, penalty), 2)
    status = "suspicious" if score >= METADATA_SUSPICIOUS_THRESHOLD else "normal"
    if missing_fields:
        reason = (
            f"Missing or invalid metadata fields: {', '.join(missing_fields)} "
            f"(gap score={score:.2f}). Incomplete provenance reflects feed/source "
            "gaps and is not proof of misinformation."
        )
    else:
        reason = "All checked source metadata fields (publisher, published_at, article_url, content) are present."

    return RiskFactorResult(
        name=name,
        label=label,
        status=status,
        score=score,
        weight=weight,
        effective_weight=0.0,
        weighted_contribution=None,
        evidence={
            "has_publisher": has_publisher,
            "has_valid_published_at": has_valid_published_at,
            "has_valid_article_url": has_valid_url,
            "has_content": has_content,
            "missing_fields": missing_fields,
            "published_at_issue": published_issue,
            "url_issue": url_issue,
        },
        reason=reason,
    )


def _tokenize(text: str) -> list[str]:
    return _TOKEN_RE.findall(text.lower())


def evaluate_duplicate_or_repeated_content(
    *,
    cursor: sqlite3.Cursor,
    article_row: sqlite3.Row | dict[str, Any],
    weight: float = INDICATOR_WEIGHTS["duplicate_or_repeated_content"],
) -> RiskFactorResult:
    """Indicator D: Detect repeated headlines or near-duplicate text across distinct URLs."""
    name = "duplicate_or_repeated_content"
    label = "Repeated or Duplicate Content"

    article_id = int(article_row["id"])
    company_id = article_row["company_id"]
    headline = str(article_row["headline"] or "")
    content = str(article_row["content"] or "")
    article_url = str(article_row["article_url"] or "")

    if company_id is not None:
        other_rows = cursor.execute(
            SELECT_COMPARISON_ARTICLES_SAME_COMPANY_SQL,
            (article_id, int(company_id)),
        ).fetchall()
        comparison_scope = f"company_id={int(company_id)}"
    else:
        other_rows = cursor.execute(
            SELECT_COMPARISON_ARTICLES_ALL_SQL,
            (article_id,),
        ).fetchall()
        comparison_scope = "all_articles"

    if not other_rows:
        return RiskFactorResult(
            name=name,
            label=label,
            status="unavailable",
            score=None,
            weight=weight,
            effective_weight=0.0,
            weighted_contribution=None,
            evidence={"comparison_scope": comparison_scope, "compared_articles": 0},
            reason="Indicator unavailable because no other persisted articles exist in scope for comparison.",
            unavailable_reason="Insufficient comparison articles in news_articles.",
        )

    target_norm_headline = " ".join(_tokenize(headline))
    target_tokens = set(_tokenize(f"{headline} {content}"))

    exact_dup_ids: list[int] = []
    max_jaccard = 0.0
    max_jaccard_article_id: int | None = None
    jaccard_pairs_evaluated = 0

    for other in other_rows:
        other_id = int(other["id"])
        other_url = str(other["article_url"] or "")
        other_headline = str(other["headline"] or "")
        other_content = str(other["content"] or "")

        if other_url != article_url and target_norm_headline:
            if " ".join(_tokenize(other_headline)) == target_norm_headline:
                exact_dup_ids.append(other_id)

        other_tokens = set(_tokenize(f"{other_headline} {other_content}"))
        if len(target_tokens) >= MIN_JACCARD_TOKENS and len(other_tokens) >= MIN_JACCARD_TOKENS:
            jaccard_pairs_evaluated += 1
            union_size = len(target_tokens | other_tokens)
            if union_size > 0:
                sim = len(target_tokens & other_tokens) / union_size
                if sim > max_jaccard:
                    max_jaccard = sim
                    max_jaccard_article_id = other_id

    exact_dup_count = len(exact_dup_ids)
    if exact_dup_count == 0 and max_jaccard < JACCARD_SIMILARITY_THRESHOLD:
        score = 0.0
    else:
        jaccard_component = (
            max(0.0, max_jaccard - JACCARD_SIMILARITY_THRESHOLD)
            / (1.0 - JACCARD_SIMILARITY_THRESHOLD)
        ) * 60.0
        score = round(
            min(100.0, exact_dup_count * EXACT_DUPLICATE_PENALTY_PER_MATCH + jaccard_component),
            2,
        )

    status = "suspicious" if score >= DUPLICATE_SUSPICIOUS_THRESHOLD else "normal"
    if status == "suspicious":
        reason = (
            f"Detected {exact_dup_count} exact headline match(es) across distinct URLs and "
            f"max Jaccard similarity {max_jaccard:.3f} (score={score:.2f}). Note: wire "
            "syndication across outlets can also trigger high text overlap."
        )
    else:
        reason = (
            f"Compared against {len(other_rows)} article(s): {exact_dup_count} exact headline "
            f"duplicate(s), max Jaccard similarity {max_jaccard:.3f} (score={score:.2f})."
        )

    return RiskFactorResult(
        name=name,
        label=label,
        status=status,
        score=score,
        weight=weight,
        effective_weight=0.0,
        weighted_contribution=None,
        evidence={
            "comparison_scope": comparison_scope,
            "compared_articles": len(other_rows),
            "exact_headline_duplicate_count": exact_dup_count,
            "exact_duplicate_article_ids": exact_dup_ids,
            "jaccard_pairs_evaluated": jaccard_pairs_evaluated,
            "max_jaccard_similarity": round(max_jaccard, 6),
            "most_similar_article_id": max_jaccard_article_id,
        },
        reason=reason,
    )


def evaluate_publisher_credibility_excluded() -> RiskFactorResult:
    """Indicator E: Explicitly report publisher credibility as excluded/unavailable."""
    return RiskFactorResult(
        name="publisher_credibility",
        label="Publisher Credibility",
        status="unavailable",
        score=None,
        weight=0.0,
        effective_weight=0.0,
        weighted_contribution=None,
        evidence={"excluded": True},
        reason=(
            "Excluded from numeric scoring because MarketMosaic does not have a "
            "curated, verifiable Indian financial publisher credibility dataset."
        ),
        unavailable_reason=(
            "No verifiable publisher credibility dataset exists; reputation scores are never invented."
        ),
    )


def aggregate_risk_factors(
    *,
    article_id: int,
    scorable_factors: Sequence[RiskFactorResult],
    excluded_factors: Sequence[RiskFactorResult] = (),
    min_coverage_threshold: float = DEFAULT_MIN_COVERAGE_THRESHOLD,
    assessed_at: str | None = None,
) -> RiskAssessmentResult:
    """Combine scorable indicators into a coverage-aware 0–100 risk assessment."""
    threshold = _validate_coverage_threshold(min_coverage_threshold)
    evaluated = [f for f in scorable_factors if f.status in {"normal", "suspicious"} and f.score is not None]
    evaluated_weight_sum = sum(f.weight for f in evaluated)
    coverage_ratio = round(
        evaluated_weight_sum / TOTAL_SCORABLE_WEIGHT if TOTAL_SCORABLE_WEIGHT > 0 else 0.0,
        4,
    )

    final_factors: list[RiskFactorResult] = []
    weighted_total = 0.0

    for factor in scorable_factors:
        if factor.status in {"normal", "suspicious"} and factor.score is not None and evaluated_weight_sum > 0:
            eff_weight = round(factor.weight / evaluated_weight_sum, 4)
            contrib = round((factor.weight / evaluated_weight_sum) * factor.score, 2)
            weighted_total += (factor.weight / evaluated_weight_sum) * factor.score
            final_factors.append(
                RiskFactorResult(
                    name=factor.name,
                    label=factor.label,
                    status=factor.status,
                    score=factor.score,
                    weight=factor.weight,
                    effective_weight=eff_weight,
                    weighted_contribution=contrib,
                    evidence=factor.evidence,
                    reason=factor.reason,
                    unavailable_reason=factor.unavailable_reason,
                )
            )
        else:
            final_factors.append(factor)

    final_factors.extend(excluded_factors)

    risk_score = round(weighted_total, 2) if evaluated and evaluated_weight_sum > 0 else None
    if risk_score is not None:
        risk_score = max(0.0, min(100.0, risk_score))

    is_sufficient = bool(evaluated) and coverage_ratio >= threshold
    risk_level = classify_risk_level(risk_score, coverage_ratio, threshold)

    evaluated_names = tuple(f.name for f in evaluated)
    unavailable_names = [f.name for f in final_factors if f.status == "unavailable"]
    suspicious_names = [f.name for f in final_factors if f.status == "suspicious"]

    coverage_pct = coverage_ratio * 100.0
    threshold_pct = threshold * 100.0

    if risk_score is None:
        explanation = (
            f"Evaluated 0 of {len(scorable_factors)} scorable indicators (0.0% weight coverage; "
            f"below {threshold_pct:.0f}% minimum threshold). Classified as 'Insufficient Data' "
            f"with no numeric risk score. Unavailable: {', '.join(unavailable_names)}."
        )
    elif not is_sufficient:
        explanation = (
            f"Evaluated {len(evaluated)} of {len(scorable_factors)} scorable indicators "
            f"({coverage_pct:.1f}% weight coverage, below {threshold_pct:.0f}% minimum threshold). "
            f"Provisional score is {risk_score:.2f}/100, classified as 'Insufficient Data' to avoid "
            f"mislabeling sparse evidence as Low risk. Included: {', '.join(evaluated_names)}. "
            f"Unavailable: {', '.join(unavailable_names)}."
        )
    else:
        suspicious_clause = (
            f" Flagged signals: {', '.join(suspicious_names)}."
            if suspicious_names
            else " No individual indicators exceeded suspicious heuristic thresholds."
        )
        unavailable_clause = (
            f" Unavailable: {', '.join(unavailable_names)}."
            if unavailable_names
            else ""
        )
        explanation = (
            f"Evaluated {len(evaluated)} of {len(scorable_factors)} scorable indicators "
            f"({coverage_pct:.1f}% weight coverage >= {threshold_pct:.0f}% threshold). "
            f"Weighted score is {risk_score:.2f}/100 ({risk_level}). "
            f"Included: {', '.join(evaluated_names)}.{suspicious_clause}{unavailable_clause}"
        )

    timestamp = assessed_at or datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    return RiskAssessmentResult(
        article_id=article_id,
        risk_score=risk_score,
        risk_level=risk_level,
        coverage_ratio=coverage_ratio,
        min_coverage_threshold=threshold,
        is_sufficient_coverage=is_sufficient,
        indicators_evaluated=len(evaluated),
        indicators_unavailable=len(unavailable_names),
        evaluated_indicator_names=evaluated_names,
        risk_factors=tuple(final_factors),
        explanation=explanation,
        methodology_note=METHODOLOGY_NOTE,
        assessed_at=timestamp,
    )


def assess_article_risk(
    article_id: int,
    db_path: Path | None = None,
    *,
    data_type: str | None = None,
    data_source: str | None = None,
    min_coverage_threshold: float = DEFAULT_MIN_COVERAGE_THRESHOLD,
) -> RiskAssessmentResult:
    """Load an article and compute its explainable misinformation-risk assessment.

    Raises:
        ValueError: If `article_id`, `data_type`, or `min_coverage_threshold` is invalid.
        LookupError: If `article_id` does not exist in `news_articles`.
    """
    validated_id = _validate_article_id(article_id)
    threshold = _validate_coverage_threshold(min_coverage_threshold)

    conn = get_connection(db_path)
    try:
        cursor = conn.cursor()
        article_row = cursor.execute(
            SELECT_ARTICLE_BY_ID_SQL,
            (validated_id,),
        ).fetchone()
        if article_row is None:
            raise LookupError(f"News article with id {validated_id} was not found.")

        sentiment_row = cursor.execute(
            SELECT_LATEST_SENTIMENT_SQL,
            (validated_id,),
        ).fetchone()

        extreme_factor = evaluate_extreme_sentiment(sentiment_row)
        divergence_factor = evaluate_sentiment_price_divergence(
            cursor=cursor,
            company_id=int(article_row["company_id"]) if article_row["company_id"] is not None else None,
            published_at=article_row["published_at"],
            sentiment_row=sentiment_row,
            data_type=data_type,
            data_source=data_source,
        )
        metadata_factor = evaluate_source_metadata_completeness(article_row)
        duplicate_factor = evaluate_duplicate_or_repeated_content(
            cursor=cursor,
            article_row=article_row,
        )
        publisher_factor = evaluate_publisher_credibility_excluded()
    finally:
        conn.close()

    return aggregate_risk_factors(
        article_id=validated_id,
        scorable_factors=(
            extreme_factor,
            divergence_factor,
            metadata_factor,
            duplicate_factor,
        ),
        excluded_factors=(publisher_factor,),
        min_coverage_threshold=threshold,
    )
