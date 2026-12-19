"""Unit and Streamlit AppTest integration tests for the Risk Analysis page."""

from __future__ import annotations

from pathlib import Path
import sys
from unittest.mock import patch

import plotly.graph_objects as go
from streamlit.testing.v1 import AppTest

FRONTEND_DIR = Path(__file__).resolve().parents[1]
if str(FRONTEND_DIR) not in sys.path:
    sys.path.insert(0, str(FRONTEND_DIR))

from api.client import (  # noqa: E402
    ApiResult,
    CompanyRecord,
    MarketMosaicApiClient,
    NewsArticleRecord,
    NewsListResponse,
    RiskAssessmentRecord,
    RiskFactorRecord,
    RiskHistoryResponse,
    RiskListResponse,
    RiskRecord,
)
from components.charts import (  # noqa: E402
    build_risk_distribution_chart,
    build_risk_factor_scores_chart,
    build_risk_history_trend_chart,
)
from config import COLORS, REFERENCE_COMPANIES  # noqa: E402
from pages.risk_analysis import compute_risk_overview, format_risk_score  # noqa: E402


def _factor(
    *,
    name: str,
    label: str,
    status: str,
    score: float | None,
    weight: float,
    effective_weight: float,
    weighted_contribution: float | None,
    reason: str = "Evaluated.",
    unavailable_reason: str | None = None,
) -> RiskFactorRecord:
    return RiskFactorRecord(
        name=name,
        label=label,
        status=status,
        score=score,
        weight=weight,
        effective_weight=effective_weight,
        weighted_contribution=weighted_contribution,
        evidence={"sample": 1} if status != "unavailable" else {},
        reason=reason,
        unavailable_reason=unavailable_reason,
    )


def _assessment(
    *,
    rec_id: int,
    article_id: int,
    risk_score: float | None,
    risk_level: str,
    assessed_at: str = "2026-12-19 10:00:00",
    coverage_ratio: float = 0.65,
    is_sufficient_coverage: bool = True,
    factors: list[RiskFactorRecord] | None = None,
) -> RiskAssessmentRecord:
    default_factors = factors or [
        _factor(
            name="extreme_sentiment",
            label="Extreme Sentiment Polarity",
            status="normal",
            score=18.5,
            weight=0.25,
            effective_weight=0.3846,
            weighted_contribution=7.12,
        ),
        _factor(
            name="sentiment_price_divergence",
            label="Sentiment-Price Divergence",
            status="unavailable",
            score=None,
            weight=0.35,
            effective_weight=0.0,
            weighted_contribution=None,
            unavailable_reason="No aligned stock_data found.",
        ),
        _factor(
            name="source_metadata_completeness",
            label="Source Metadata Completeness",
            status="normal",
            score=0.0,
            weight=0.20,
            effective_weight=0.3077,
            weighted_contribution=0.0,
        ),
        _factor(
            name="duplicate_or_repeated_content",
            label="Repeated or Duplicate Content",
            status="normal",
            score=0.0,
            weight=0.20,
            effective_weight=0.3077,
            weighted_contribution=0.0,
        ),
        _factor(
            name="publisher_credibility",
            label="Publisher Credibility",
            status="unavailable",
            score=None,
            weight=0.0,
            effective_weight=0.0,
            weighted_contribution=None,
            unavailable_reason="Excluded: no curated publisher registry.",
        ),
    ]
    return RiskAssessmentRecord(
        id=rec_id,
        article_id=article_id,
        risk_score=risk_score,
        risk_level=risk_level,
        coverage_ratio=coverage_ratio,
        min_coverage_threshold=0.40,
        is_sufficient_coverage=is_sufficient_coverage,
        indicators_evaluated=sum(1 for f in default_factors if f.status != "unavailable"),
        indicators_unavailable=sum(1 for f in default_factors if f.status == "unavailable"),
        evaluated_indicator_names=[
            f.name for f in default_factors if f.status != "unavailable"
        ],
        risk_factors=default_factors,
        explanation=f"Weighted score {risk_score} ({risk_level}).",
        methodology_note="Heuristic indicator only.",
        assessed_at=assessed_at,
    )


def _risk_record(
    *,
    rec_id: int,
    article_id: int,
    symbol: str,
    headline: str,
    risk_score: float | None,
    risk_level: str,
    assessed_at: str = "2026-12-19 10:00:00",
    coverage_ratio: float = 0.65,
    is_sufficient_coverage: bool = True,
) -> RiskRecord:
    base = _assessment(
        rec_id=rec_id,
        article_id=article_id,
        risk_score=risk_score,
        risk_level=risk_level,
        assessed_at=assessed_at,
        coverage_ratio=coverage_ratio,
        is_sufficient_coverage=is_sufficient_coverage,
    )
    return RiskRecord(
        id=base.id,
        article_id=base.article_id,
        risk_score=base.risk_score,
        risk_level=base.risk_level,
        coverage_ratio=base.coverage_ratio,
        min_coverage_threshold=base.min_coverage_threshold,
        is_sufficient_coverage=base.is_sufficient_coverage,
        indicators_evaluated=base.indicators_evaluated,
        indicators_unavailable=base.indicators_unavailable,
        evaluated_indicator_names=base.evaluated_indicator_names,
        risk_factors=base.risk_factors,
        explanation=base.explanation,
        methodology_note=base.methodology_note,
        assessed_at=base.assessed_at,
        headline=headline,
        article_url=f"https://example.com/{article_id}",
        publisher="Mint",
        published_at="2026-12-19T06:00:00Z",
        company_id=1,
        company_symbol=symbol,
        company_name=symbol,
    )


def test_format_risk_score_and_overview_preserve_null_scores() -> None:
    assert format_risk_score(None) == "Not available"
    assert format_risk_score(0.0) == "0.00 / 100"

    records = [
        _risk_record(
            rec_id=1,
            article_id=1,
            symbol="HDFCBANK",
            headline="HDFC update",
            risk_score=20.0,
            risk_level="Low",
        ),
        _risk_record(
            rec_id=2,
            article_id=2,
            symbol="TCS",
            headline="TCS shock",
            risk_score=60.0,
            risk_level="High",
        ),
        _risk_record(
            rec_id=3,
            article_id=3,
            symbol="INFY",
            headline="INFY sparse",
            risk_score=None,
            risk_level="Insufficient Data",
            coverage_ratio=0.0,
            is_sufficient_coverage=False,
        ),
    ]

    overview = compute_risk_overview(records)
    assert overview["total_records"] == 3
    assert overview["numeric_score_count"] == 2
    assert overview["sufficient_coverage_count"] == 2
    assert overview["insufficient_count"] == 1
    assert overview["average_score"] == 40.0  # (20 + 60) / 2, excluding NULL!
    assert overview["distribution"] == {
        "Low": 1,
        "Moderate": 0,
        "High": 1,
        "Critical": 0,
        "Insufficient Data": 1,
    }


def test_risk_charts_use_design_tokens_and_exclude_unavailable_or_null_values() -> None:
    # Empty charts have annotations and zero fake points
    empty_dist = build_risk_distribution_chart(
        "All", {"Low": 0, "Moderate": 0, "High": 0, "Critical": 0, "Insufficient Data": 0}
    )
    empty_factors = build_risk_factor_scores_chart("Article #1", [])
    empty_trend = build_risk_history_trend_chart("Article #1", [])

    for fig in (empty_dist, empty_factors, empty_trend):
        assert isinstance(fig, go.Figure)
        assert fig.layout.paper_bgcolor == COLORS["soft_ivory"]
        assert len(fig.layout.annotations) == 1

    # Factor chart must exclude unavailable factors rather than plotting them as 0
    assessment = _assessment(rec_id=1, article_id=1, risk_score=18.5, risk_level="Low")
    pop_factors = build_risk_factor_scores_chart("Article #1", assessment.risk_factors)
    assert len(pop_factors.data[0].y) == 3  # 2 unavailable excluded
    assert "Sentiment-Price Divergence" not in list(pop_factors.data[0].y)
    assert "Publisher Credibility" not in list(pop_factors.data[0].y)

    # Trend chart must preserve chronological order and omit NULL risk_score entries
    newest_first_history = [
        _assessment(rec_id=3, article_id=1, risk_score=55.0, risk_level="High", assessed_at="2026-12-19 12:00:00"),
        _assessment(rec_id=2, article_id=1, risk_score=None, risk_level="Insufficient Data", assessed_at="2026-12-19 11:00:00", is_sufficient_coverage=False),
        _assessment(rec_id=1, article_id=1, risk_score=15.0, risk_level="Low", assessed_at="2026-12-19 10:00:00"),
    ]
    pop_trend = build_risk_history_trend_chart("Article #1", newest_first_history)
    assert list(pop_trend.data[0].y) == [15.0, 55.0]


def test_risk_page_renders_analysis_explainability_history_filters_and_pagination() -> None:
    app_path = str(FRONTEND_DIR / "app.py")
    live_companies = [CompanyRecord.from_dict(item) for item in REFERENCE_COMPANIES]
    articles = [
        NewsArticleRecord(
            id=1,
            company_id=1,
            company_name="HDFC Bank",
            company_symbol="HDFCBANK",
            headline="HDFC Bank deposit growth continues",
            publisher="Mint",
            content="Steady Q3 deposits.",
            article_url="https://example.com/hdfc-1",
            published_at="2026-12-19T06:00:00Z",
            collected_at="2026-12-19T08:00:00Z",
        )
    ]

    # Build 12 assessments to test pagination (> 10 per page) + NULL score + Insufficient Data
    all_risk_records = [
        _risk_record(
            rec_id=12,
            article_id=1,
            symbol="HDFCBANK",
            headline="HDFC Bank sparse assessment",
            risk_score=None,
            risk_level="Insufficient Data",
            assessed_at="2026-12-19 12:00:00",
            coverage_ratio=0.20,
            is_sufficient_coverage=False,
        )
    ] + [
        _risk_record(
            rec_id=i,
            article_id=1,
            symbol="HDFCBANK",
            headline=f"HDFC Bank deposit growth {i}",
            risk_score=20.0 + i,
            risk_level="Moderate" if (20 + i) >= 25 else "Low",
            assessed_at=f"2026-12-19 10:{i:02d}:00",
        )
        for i in range(11, 0, -1)
    ]
    history_records: list[RiskAssessmentRecord] = [
        _assessment(
            rec_id=2,
            article_id=1,
            risk_score=28.0,
            risk_level="Moderate",
            assessed_at="2026-12-19 11:00:00",
        ),
        _assessment(
            rec_id=1,
            article_id=1,
            risk_score=None,
            risk_level="Insufficient Data",
            assessed_at="2026-12-19 10:00:00",
            coverage_ratio=0.20,
            is_sufficient_coverage=False,
        ),
    ]

    def fake_list_risk(
        symbol=None,
        risk_level=None,
        min_score=None,
        max_score=None,
        q=None,
        limit=20,
        offset=0,
    ):
        filtered = list(all_risk_records)
        if symbol:
            filtered = [r for r in filtered if r.company_symbol == symbol]
        if risk_level:
            filtered = [r for r in filtered if r.risk_level == risk_level]
        if q:
            filtered = [r for r in filtered if q.lower() in r.headline.lower()]
        return ApiResult(
            ok=True,
            data=RiskListResponse(
                total=len(filtered),
                limit=limit,
                offset=offset,
                items=filtered[offset : offset + limit],
            ),
        )

    triggered_result = _assessment(
        rec_id=99,
        article_id=1,
        risk_score=14.0,
        risk_level="Low",
        assessed_at="2026-12-19 13:00:00",
    )

    with (
        patch.object(
            MarketMosaicApiClient,
            "check_health",
            return_value=ApiResult(ok=True, data={"status": "ok", "version": "0.1.0"}),
        ),
        patch.object(
            MarketMosaicApiClient,
            "list_companies",
            return_value=ApiResult(ok=True, data=live_companies),
        ),
        patch.object(
            MarketMosaicApiClient,
            "list_news",
            return_value=ApiResult(
                ok=True, data=NewsListResponse(total=1, limit=100, offset=0, items=articles)
            ),
        ),
        patch.object(MarketMosaicApiClient, "list_risk_assessments", side_effect=fake_list_risk),
        patch.object(
            MarketMosaicApiClient,
            "get_article_risk_history",
            return_value=ApiResult(
                ok=True,
                data=RiskHistoryResponse(article_id=1, total=len(history_records), items=history_records),
            ),
        ),
        patch.object(
            MarketMosaicApiClient,
            "analyse_article_risk",
            return_value=ApiResult(ok=True, data=triggered_result),
        ) as mock_analyse,
    ):
        at = AppTest.from_file(app_path, default_timeout=15)
        at.run()
        at.sidebar.button(key="nav_btn_risk_analysis").click().run()
        assert not at.exception
        # Must NOT trigger POST /api/risk/analyse automatically on load
        mock_analyse.assert_not_called()

        page_md = "\n".join(m.value for m in at.markdown)
        assert "Extreme Sentiment Polarity" in page_md
        assert "Sentiment-Price Divergence" in page_md
        assert "Publisher Credibility" in page_md
        assert "UNAVAILABLE" in page_md
        assert "No aligned stock_data found." in page_md

        # Null score in history dataframe must render as "Not available"
        history_df = at.dataframe[0].value
        assert "Not available" in history_df["Risk Score"].tolist()
        assert history_df["Assessment ID"].tolist() == [2, 1]  # newest first

        # Explorer dataframe page 1 (10 rows) + Next Page button -> page 2 (2 rows)
        explorer_df_p1 = at.dataframe[1].value
        assert len(explorer_df_p1) == 10
        assert "Not available" in explorer_df_p1["Risk Score"].tolist()
        at.button(key="risk_next_page").click().run()
        assert not at.exception
        assert len(at.dataframe[1].value) == 2

        # Filter by Insufficient Data
        at.selectbox(key="risk_explorer_level").select("Insufficient Data").run()
        assert not at.exception
        assert len(at.dataframe[1].value) == 1

        # Trigger explicit POST analysis
        at.button(key="risk_assess_btn").click().run()
        assert not at.exception
        mock_analyse.assert_called_once_with(1)
        assert "Assessment #99 saved: Low" in "\n".join(s.value for s in at.success)


def test_risk_page_empty_error_timeout_and_insufficient_data_states() -> None:
    app_path = str(FRONTEND_DIR / "app.py")
    live_companies = [CompanyRecord.from_dict(item) for item in REFERENCE_COMPANIES]
    sample_article = NewsArticleRecord(
        id=1,
        company_id=3,
        company_name="TCS",
        company_symbol="TCS",
        headline="TCS update",
        publisher="Mint",
        content="Snippet.",
        article_url="https://example.com/tcs",
        published_at="2026-12-19T06:00:00Z",
        collected_at="2026-12-19T08:00:00Z",
    )

    # 1. Empty state + Insufficient Data button response
    insufficient_res = _assessment(
        rec_id=5,
        article_id=1,
        risk_score=0.0,
        risk_level="Insufficient Data",
        coverage_ratio=0.20,
        is_sufficient_coverage=False,
    )
    with (
        patch.object(
            MarketMosaicApiClient,
            "check_health",
            return_value=ApiResult(ok=True, data={"status": "ok", "version": "0.1.0"}),
        ),
        patch.object(
            MarketMosaicApiClient,
            "list_companies",
            return_value=ApiResult(ok=True, data=live_companies),
        ),
        patch.object(
            MarketMosaicApiClient,
            "list_news",
            return_value=ApiResult(
                ok=True, data=NewsListResponse(total=1, limit=100, offset=0, items=[sample_article])
            ),
        ),
        patch.object(
            MarketMosaicApiClient,
            "list_risk_assessments",
            return_value=ApiResult(
                ok=True, data=RiskListResponse(total=0, limit=100, offset=0, items=[])
            ),
        ),
        patch.object(
            MarketMosaicApiClient,
            "get_article_risk_history",
            return_value=ApiResult(
                ok=True, data=RiskHistoryResponse(article_id=1, total=0, items=[])
            ),
        ),
        patch.object(
            MarketMosaicApiClient,
            "analyse_article_risk",
            return_value=ApiResult(ok=True, data=insufficient_res),
        ),
    ):
        at = AppTest.from_file(app_path, default_timeout=15)
        at.run()
        at.sidebar.button(key="nav_btn_risk_analysis").click().run()
        assert not at.exception
        assert "No Risk Assessments Recorded for Article #1" in "\n".join(
            m.value for m in at.markdown
        )

        at.button(key="risk_assess_btn").click().run()
        assert not at.exception
        assert "Insufficient Data" in "\n".join(w.value for w in at.warning)

    # 2. API timeout / 500 failure handling
    with (
        patch.object(
            MarketMosaicApiClient,
            "check_health",
            return_value=ApiResult(ok=True, data={"status": "ok", "version": "0.1.0"}),
        ),
        patch.object(
            MarketMosaicApiClient,
            "list_companies",
            return_value=ApiResult(ok=True, data=live_companies),
        ),
        patch.object(
            MarketMosaicApiClient,
            "list_news",
            return_value=ApiResult(
                ok=True, data=NewsListResponse(total=1, limit=100, offset=0, items=[sample_article])
            ),
        ),
        patch.object(
            MarketMosaicApiClient,
            "list_risk_assessments",
            return_value=ApiResult(
                ok=False, error="Request timed out after 4.0s.", is_connection_error=True
            ),
        ),
        patch.object(
            MarketMosaicApiClient,
            "get_article_risk_history",
            return_value=ApiResult(ok=False, status_code=500, error="DB query failed"),
        ),
        patch.object(
            MarketMosaicApiClient,
            "analyse_article_risk",
            return_value=ApiResult(ok=False, status_code=500, error="Assessment persistence failed"),
        ),
    ):
        at_err = AppTest.from_file(app_path, default_timeout=15)
        at_err.run()
        at_err.sidebar.button(key="nav_btn_risk_analysis").click().run()
        at_err.button(key="risk_assess_btn").click().run()
        assert not at_err.exception
        assert "Assessment persistence failed" in "\n".join(e.value for e in at_err.error)
        assert "Unable to Retrieve Risk Overview" in "\n".join(m.value for m in at_err.markdown)
