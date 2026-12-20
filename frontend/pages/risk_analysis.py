"""Page 5 — Explainable Misinformation Risk Analysis."""

from __future__ import annotations

import html
from typing import TYPE_CHECKING, Any

import streamlit as st

from api.client import (
    MarketMosaicApiClient,
    NewsArticleRecord,
    RiskAssessmentRecord,
    RiskFactorRecord,
    RiskRecord,
)
from components.cards import render_empty_state, render_kpi_row
from components.charts import (
    build_risk_distribution_chart,
    build_risk_factor_scores_chart,
    build_risk_history_trend_chart,
)
from components.layout import (
    render_backend_status_banner,
    render_integrity_notice,
    render_page_header,
    render_section_header,
)
from config import API_BASE_URL

if TYPE_CHECKING:
    from app import FrontendContext

RISK_PAGE_SIZE = 10
RISK_FETCH_BATCH = 100
MAX_PAGINATION_PAGES = 100
RISK_LEVEL_OPTIONS = (
    "All Risk Levels",
    "Low",
    "Moderate",
    "High",
    "Critical",
    "Insufficient Data",
)


def format_risk_score(score: float | None) -> str:
    """Format a nullable numeric risk score without ever converting None to 0."""
    if score is None:
        return "Not available"
    return f"{score:.2f} / 100"


def fetch_all_news_for_risk(
    client: MarketMosaicApiClient,
    symbol: str | None = None,
    page_size: int = RISK_FETCH_BATCH,
    max_pages: int = MAX_PAGINATION_PAGES,
) -> tuple[list[NewsArticleRecord], str | None]:
    """Retrieve paginated persisted news articles for article-level risk selection."""
    collected: list[NewsArticleRecord] = []
    offset = 0
    for _ in range(max_pages):
        res = client.list_news(symbol=symbol, limit=page_size, offset=offset)
        if not res.ok or res.data is None:
            return [], res.error or "Failed to retrieve persisted news articles."
        page_items = res.data.items
        if not page_items:
            break
        collected.extend(page_items)
        offset += len(page_items)
        if len(collected) >= res.data.total or len(page_items) < page_size:
            break
    return collected, None


def fetch_all_risk_assessments(
    client: MarketMosaicApiClient,
    symbol: str | None = None,
    page_size: int = RISK_FETCH_BATCH,
    max_pages: int = MAX_PAGINATION_PAGES,
) -> tuple[list[RiskRecord], str | None]:
    """Retrieve paginated persisted risk assessments for overview metrics."""
    collected: list[RiskRecord] = []
    offset = 0
    for _ in range(max_pages):
        res = client.list_risk_assessments(symbol=symbol, limit=page_size, offset=offset)
        if not res.ok or res.data is None:
            return [], res.error or "Unable to retrieve persisted risk assessments."
        page_items = res.data.items
        if not page_items:
            break
        collected.extend(page_items)
        offset += len(page_items)
        if len(collected) >= res.data.total or len(page_items) < page_size:
            break
    return collected, None


def compute_risk_overview(records: list[RiskRecord]) -> dict[str, Any]:
    """Compute aggregate overview metrics while preserving NULL risk scores."""
    distribution: dict[str, int] = {
        "Low": 0,
        "Moderate": 0,
        "High": 0,
        "Critical": 0,
        "Insufficient Data": 0,
    }
    numeric_scores: list[float] = []
    sufficient_count = 0

    for rec in records:
        if rec.risk_level in distribution:
            distribution[rec.risk_level] += 1
        if rec.is_sufficient_coverage:
            sufficient_count += 1
        if rec.risk_score is not None:
            numeric_scores.append(rec.risk_score)

    avg_score = (
        round(sum(numeric_scores) / len(numeric_scores), 2)
        if numeric_scores
        else None
    )

    return {
        "total_records": len(records),
        "numeric_score_count": len(numeric_scores),
        "sufficient_coverage_count": sufficient_count,
        "insufficient_count": distribution["Insufficient Data"],
        "average_score": avg_score,
        "distribution": distribution,
    }


def _format_article_option(article: NewsArticleRecord) -> str:
    symbol = article.company_symbol or "UNLINKED"
    publisher = article.publisher or "Unknown Publisher"
    return f"[#{article.id} · {symbol}] {article.headline} ({publisher})"


def _status_badge_variant(status: str) -> str:
    if status == "suspicious":
        return "offline"
    if status == "normal":
        return "online"
    return "pending"


def _risk_level_badge_variant(risk_level: str) -> str:
    if risk_level in {"High", "Critical"}:
        return "offline"
    if risk_level == "Low":
        return "online"
    return "pending"


def _render_factor_breakdown(factors: list[RiskFactorRecord]) -> None:
    """Render each indicator's status, score, weight, contribution, and explanation."""
    for factor in factors:
        status_cls = f"mm-risk-factor-{html.escape(factor.status)}"
        badge_cls = f"mm-badge-{_status_badge_variant(factor.status)}"
        score_text = format_risk_score(factor.score) if factor.score is not None else "Not available"
        contrib_text = (
            f"{factor.weighted_contribution:.2f}"
            if factor.weighted_contribution is not None
            else "Not available"
        )
        eff_weight_text = (
            f"{factor.effective_weight * 100:.1f}%"
            if factor.status in {"normal", "suspicious"}
            else "Excluded (0.0%)"
        )
        detail_text = factor.unavailable_reason or factor.reason

        st.markdown(
            f"""
            <div class="mm-risk-factor-card {status_cls}">
                <div class="mm-header-top-row" style="margin-bottom:0.25rem;">
                    <span class="mm-card-title" style="margin:0;">{html.escape(factor.label)}</span>
                    <span class="mm-badge {badge_cls}">{html.escape(factor.status.upper())}</span>
                </div>
                <div class="mm-risk-factor-grid">
                    <div>
                        <div class="mm-dossier-field-label">Indicator Score</div>
                        <div class="mm-dossier-field-val">{html.escape(score_text)}</div>
                    </div>
                    <div>
                        <div class="mm-dossier-field-label">Configured Weight</div>
                        <div class="mm-dossier-field-val">{factor.weight * 100:.0f}%</div>
                    </div>
                    <div>
                        <div class="mm-dossier-field-label">Effective Weight</div>
                        <div class="mm-dossier-field-val">{html.escape(eff_weight_text)}</div>
                    </div>
                    <div>
                        <div class="mm-dossier-field-label">Weighted Contribution</div>
                        <div class="mm-dossier-field-val">{html.escape(contrib_text)}</div>
                    </div>
                </div>
                <p class="mm-card-body">{html.escape(detail_text)}</p>
            </div>
            """,
            unsafe_allow_html=True,
        )
        if factor.evidence:
            with st.expander(f"Raw Evidence — {factor.label}", expanded=False):
                st.json(factor.evidence)


def _render_assessment_summary_card(assessment: RiskAssessmentRecord) -> None:
    """Render top-line metrics and coverage status for one risk assessment."""
    score_display = format_risk_score(assessment.risk_score)
    coverage_display = (
        f"{assessment.coverage_ratio * 100:.1f}% "
        f"(min {assessment.min_coverage_threshold * 100:.0f}%)"
    )
    included_display = (
        ", ".join(assessment.evaluated_indicator_names)
        if assessment.evaluated_indicator_names
        else "None"
    )
    badge_variant = _risk_level_badge_variant(assessment.risk_level)

    st.markdown(
        f"""
        <div class="mm-dossier">
            <div class="mm-header-top-row" style="margin-bottom:0.25rem;">
                <span class="mm-eyebrow">ASSESSMENT #{assessment.id} · ARTICLE #{assessment.article_id}</span>
                <span class="mm-badge mm-badge-{badge_variant}">{html.escape(assessment.risk_level)}</span>
            </div>
            <p class="mm-card-body" style="color:var(--mm-espresso); margin-bottom:0.65rem;">
                {html.escape(assessment.explanation)}
            </p>
            <div class="mm-dossier-grid">
                <div>
                    <div class="mm-dossier-field-label">Risk Score</div>
                    <div class="mm-dossier-field-val">{html.escape(score_display)}</div>
                </div>
                <div>
                    <div class="mm-dossier-field-label">Coverage Ratio</div>
                    <div class="mm-dossier-field-val">{html.escape(coverage_display)}</div>
                </div>
                <div>
                    <div class="mm-dossier-field-label">Indicators Evaluated</div>
                    <div class="mm-dossier-field-val">
                        {assessment.indicators_evaluated} evaluated / {assessment.indicators_unavailable} unavailable
                    </div>
                </div>
                <div>
                    <div class="mm-dossier-field-label">Assessed At</div>
                    <div class="mm-dossier-field-val">{html.escape(assessment.assessed_at)}</div>
                </div>
            </div>
            <div style="margin-top:0.65rem; font-size:0.78rem; color:var(--mm-muted-taupe);">
                <strong>Included indicators:</strong> <span class="mm-mono">{html.escape(included_display)}</span>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    if not assessment.is_sufficient_coverage:
        st.info(
            "Classification is 'Insufficient Data' because evaluated indicator coverage "
            f"({assessment.coverage_ratio * 100:.1f}%) is below the "
            f"{assessment.min_coverage_threshold * 100:.0f}% minimum threshold. "
            "Missing data is never treated as Low-risk evidence."
        )


def _render_overview_section(
    ctx: FrontendContext,
    selected_symbol: str | None,
    selected_scope: str,
) -> None:
    """Section A: Aggregate overview KPIs and risk-level distribution chart."""
    render_section_header(
        label="RISK OVERVIEW",
        title="Assessment Coverage & Distribution",
        description=(
            "Counts distinguish total returned assessments from records with numeric "
            "scores. Average score excludes NULL-score records."
        ),
    )

    records, err = fetch_all_risk_assessments(ctx.client, symbol=selected_symbol)
    if err is not None:
        render_empty_state(
            eyebrow="RISK QUERY ERROR",
            title="Unable to Retrieve Risk Overview",
            body=err,
            badge_text="API Error",
        )
        return

    overview = compute_risk_overview(records)
    dist = overview["distribution"]
    avg_text = (
        f"{overview['average_score']:.2f}"
        if overview["average_score"] is not None
        else "Not available"
    )
    avg_meta = (
        f"Mean across {overview['numeric_score_count']} scorable records"
        if overview["numeric_score_count"] > 0
        else "No numeric risk scores yet"
    )

    render_kpi_row(
        [
            {
                "label": "Assessed Records",
                "value": str(overview["total_records"]),
                "meta": f"{overview['sufficient_coverage_count']} with >= 40% coverage",
                "pending": overview["total_records"] == 0,
            },
            {
                "label": "Avg Numeric Score",
                "value": avg_text,
                "meta": avg_meta,
                "pending": overview["average_score"] is None,
            },
            {
                "label": "High / Critical",
                "value": str(dist["High"] + dist["Critical"]),
                "meta": f"High: {dist['High']} · Critical: {dist['Critical']}",
                "pending": overview["total_records"] == 0,
            },
            {
                "label": "Low / Moderate",
                "value": str(dist["Low"] + dist["Moderate"]),
                "meta": f"Low: {dist['Low']} · Moderate: {dist['Moderate']}",
                "pending": overview["total_records"] == 0,
            },
            {
                "label": "Insufficient Data",
                "value": str(dist["Insufficient Data"]),
                "meta": "Below 40% coverage threshold",
                "pending": overview["total_records"] == 0,
            },
        ]
    )

    dist_fig = build_risk_distribution_chart(selected_scope, dist)
    st.plotly_chart(dist_fig, width="stretch", config={"displayModeBar": False})


def _render_article_analysis_and_history(
    ctx: FrontendContext,
    selected_symbol: str | None,
) -> None:
    """Sections C, D, and E: Article assessment trigger, explainability, and history."""
    render_section_header(
        label="ARTICLE RISK ANALYSIS",
        title="Evaluate an Article & Inspect Indicator Breakdown",
        description=(
            "Select a persisted article and click Assess Misinformation Risk to run "
            "the backend heuristic engine on existing news, sentiment, and stock records."
        ),
    )

    articles, news_err = fetch_all_news_for_risk(ctx.client, symbol=selected_symbol)
    if news_err is not None:
        render_empty_state(
            eyebrow="NEWS REPOSITORY UNAVAILABLE",
            title="Unable to Load Articles for Risk Analysis",
            body=news_err,
            badge_text="API Error",
        )
        return

    if not articles:
        render_empty_state(
            eyebrow="NO ARTICLES AVAILABLE",
            title="No Persisted News Articles Found",
            body=(
                "No stored articles match the selected company scope. Ingest financial "
                "news on the News Explorer page before running risk assessments."
            ),
            badge_text="news_articles Empty",
        )
        return

    article_map = {_format_article_option(art): art for art in articles}
    selected_label = st.selectbox(
        "Select Persisted Article",
        options=list(article_map.keys()),
        key="risk_article_select",
    )
    selected_article = article_map[selected_label]

    btn_col, info_col = st.columns([1.3, 2.7], vertical_alignment="center")
    with btn_col:
        trigger_clicked = st.button(
            "Assess Misinformation Risk",
            key="risk_assess_btn",
            type="primary",
        )
    with info_col:
        st.caption(
            f"Article #{selected_article.id} · "
            f"{selected_article.company_symbol or 'UNLINKED'} · "
            f"{selected_article.publisher or 'Unknown Publisher'}"
        )

    latest_triggered: RiskAssessmentRecord | None = None
    if trigger_clicked:
        with st.spinner("Evaluating deterministic misinformation-risk indicators..."):
            assess_res = ctx.client.analyse_article_risk(selected_article.id)
        if not assess_res.ok or assess_res.data is None:
            st.error(assess_res.error or "Risk assessment request failed.")
        else:
            latest_triggered = assess_res.data
            score_label = format_risk_score(latest_triggered.risk_score)
            if latest_triggered.is_sufficient_coverage:
                st.success(
                    f"Assessment #{latest_triggered.id} saved: {latest_triggered.risk_level} "
                    f"(Score: {score_label}, Coverage: {latest_triggered.coverage_ratio * 100:.1f}%, "
                    f"Assessed at: {latest_triggered.assessed_at})"
                )
            else:
                st.warning(
                    f"Assessment #{latest_triggered.id} saved as 'Insufficient Data' "
                    f"(Provisional score: {score_label}, Coverage: "
                    f"{latest_triggered.coverage_ratio * 100:.1f}% < "
                    f"{latest_triggered.min_coverage_threshold * 100:.0f}% threshold)."
                )

    with st.spinner("Loading article assessment history..."):
        history_res = ctx.client.get_article_risk_history(selected_article.id)

    if not history_res.ok or history_res.data is None:
        st.warning(
            history_res.error
            or "Unable to retrieve risk assessment history for this article."
        )
        history_items: list[RiskAssessmentRecord] = []
    else:
        history_items = history_res.data.items

    active_assessment = latest_triggered or (history_items[0] if history_items else None)
    if active_assessment is None:
        render_empty_state(
            eyebrow="ARTICLE ASSESSMENT STATUS",
            title=f"No Risk Assessments Recorded for Article #{selected_article.id}",
            body=(
                "Click 'Assess Misinformation Risk' above to evaluate available "
                "indicators and record the first historical assessment."
            ),
            badge_text="Unassessed Article",
        )
        return

    render_section_header(
        label="EXPLAINABILITY DOSSIER",
        title=f"Indicator Breakdown — Article #{selected_article.id}",
    )
    _render_assessment_summary_card(active_assessment)

    factor_fig = build_risk_factor_scores_chart(
        f"Article #{selected_article.id}", active_assessment.risk_factors
    )
    st.plotly_chart(factor_fig, width="stretch", config={"displayModeBar": False})

    _render_factor_breakdown(active_assessment.risk_factors)

    render_section_header(
        label="ASSESSMENT HISTORY",
        title=f"Historical Assessments for Article #{selected_article.id}",
        description="Ordered newest first. NULL scores are shown as 'Not available' and omitted from the numeric trend.",
    )
    if history_items:
        trend_fig = build_risk_history_trend_chart(
            f"Article #{selected_article.id}", history_items
        )
        st.plotly_chart(trend_fig, width="stretch", config={"displayModeBar": False})
        st.markdown('<div class="mm-history-spacer"></div>', unsafe_allow_html=True)

        history_rows = [
            {
                "Assessment ID": item.id,
                "Risk Level": item.risk_level,
                "Risk Score": format_risk_score(item.risk_score),
                "Coverage": f"{item.coverage_ratio * 100:.1f}%",
                "Evaluated / Unavailable": (
                    f"{item.indicators_evaluated} / {item.indicators_unavailable}"
                ),
                "Assessed At": item.assessed_at,
            }
            for item in history_items
        ]
        st.dataframe(history_rows, width="stretch", hide_index=True)


def _render_assessment_explorer(
    ctx: FrontendContext,
    selected_symbol: str | None,
) -> None:
    """Section B: Filterable, searchable, paginated persisted risk assessment explorer."""
    render_section_header(
        label="ASSESSMENT EXPLORER",
        title="Browse Stored Risk Assessments",
        description=(
            "Filter persisted risk evaluations by classification, keyword, or numeric "
            "score range across stored records."
        ),
    )

    f_col1, f_col2, f_col3 = st.columns([1.4, 1.8, 1.2], vertical_alignment="bottom")
    with f_col1:
        selected_level = st.selectbox(
            "Risk Level Filter",
            options=list(RISK_LEVEL_OPTIONS),
            key="risk_explorer_level",
        )
    with f_col2:
        search_q = st.text_input(
            "Search Headline or Explanation",
            placeholder="Search headline, company, signal...",
            key="risk_explorer_search",
        ).strip()
    with f_col3:
        use_score_range = st.checkbox(
            "Filter by Score Range",
            value=False,
            key="risk_explorer_use_range",
        )

    min_score: float | None = None
    max_score: float | None = None
    if use_score_range:
        s_col1, s_col2 = st.columns(2)
        with s_col1:
            min_score = float(
                st.number_input(
                    "Minimum Score",
                    min_value=0.0,
                    max_value=100.0,
                    value=0.0,
                    step=5.0,
                    key="risk_explorer_min_score",
                )
            )
        with s_col2:
            max_score = float(
                st.number_input(
                    "Maximum Score",
                    min_value=0.0,
                    max_value=100.0,
                    value=100.0,
                    step=5.0,
                    key="risk_explorer_max_score",
                )
            )
        if min_score > max_score:
            st.warning("Minimum score cannot exceed maximum score.")
            return

    level_param = None if selected_level == "All Risk Levels" else selected_level
    filter_sig = (selected_symbol, level_param, search_q, min_score, max_score)
    if st.session_state.get("risk_explorer_sig") != filter_sig:
        st.session_state["risk_explorer_sig"] = filter_sig
        st.session_state["risk_explorer_page"] = 0

    page_idx = int(st.session_state.get("risk_explorer_page", 0))

    with st.spinner("Querying stored risk assessments..."):
        list_res = ctx.client.list_risk_assessments(
            symbol=selected_symbol,
            risk_level=level_param,
            min_score=min_score,
            max_score=max_score,
            q=search_q or None,
            limit=RISK_PAGE_SIZE,
            offset=page_idx * RISK_PAGE_SIZE,
        )

    if not list_res.ok or list_res.data is None:
        render_empty_state(
            eyebrow="EXPLORER QUERY ERROR",
            title="Unable to Query Stored Risk Assessments",
            body=list_res.error or "Backend returned an unexpected error from GET /api/risk.",
            badge_text="API Error",
        )
        return

    payload = list_res.data
    if payload.total == 0:
        render_empty_state(
            eyebrow="NO ASSESSMENTS FOUND",
            title="No Stored Risk Assessments Match Your Filters",
            body=(
                "Run an article assessment above or adjust your company, risk-level, "
                "search, or score-range filters."
            ),
            badge_text="0 Records",
        )
        return

    table_rows = [
        {
            "Assessment ID": item.id,
            "Company": item.company_symbol or "UNLINKED",
            "Headline": item.headline,
            "Risk Level": item.risk_level,
            "Risk Score": format_risk_score(item.risk_score),
            "Coverage": f"{item.coverage_ratio * 100:.1f}%",
            "Assessed At": item.assessed_at,
        }
        for item in payload.items
    ]
    st.dataframe(table_rows, width="stretch", hide_index=True)

    total_pages = max(1, (payload.total + RISK_PAGE_SIZE - 1) // RISK_PAGE_SIZE)
    if payload.total > RISK_PAGE_SIZE:
        p_col1, p_col2, p_col3 = st.columns([1, 2, 1])
        with p_col1:
            if st.button(
                "← Previous Assessments",
                disabled=page_idx <= 0,
                key="risk_prev_page",
                width="stretch",
            ):
                st.session_state["risk_explorer_page"] = max(0, page_idx - 1)
                st.rerun()
        with p_col2:
            st.caption(
                f"Page {page_idx + 1} of {total_pages} · {payload.total} matching assessments"
            )
        with p_col3:
            if st.button(
                "Next Assessments →",
                disabled=(page_idx + 1) >= total_pages,
                key="risk_next_page",
                width="stretch",
            ):
                st.session_state["risk_explorer_page"] = page_idx + 1
                st.rerun()


def render_risk_analysis(ctx: FrontendContext) -> None:
    """Render the explainable misinformation-risk analysis workspace."""
    status_label = (
        "Heuristic Risk Engine Ready"
        if ctx.backend_online
        else "Backend Offline · Risk Engine Unavailable"
    )
    status_variant = "online" if ctx.backend_online else "offline"

    render_page_header(
        eyebrow="EVIDENCE-LED SIGNAL ANALYSIS",
        title="Misinformation Risk Analysis",
        subtitle=(
            "Deterministic, coverage-aware risk indicators combining persisted news, "
            "FinBERT sentiment, and aligned NSE market data—never automated accusations."
        ),
        status_label=status_label,
        status_variant=status_variant,
    )

    render_backend_status_banner(
        backend_online=ctx.backend_online,
        error_message=ctx.backend_error,
        api_url=API_BASE_URL,
    )

    render_integrity_notice(
        title="Methodology & Analytical Integrity Safeguard",
        body=(
            "This score is a heuristic risk indicator for review, NOT a probability "
            "that an article is misinformation. Sentiment–price divergence is an "
            "investigative signal and never proof of falsehood. Missing data reduces "
            "coverage and classifies assessments below 40% coverage as 'Insufficient Data'. "
            "Publisher credibility is excluded until a curated publisher registry exists."
        ),
        variant="gold",
    )

    company_map = {f"{c.symbol} — {c.name}": c.symbol for c in ctx.companies}
    company_options = ["All Tracked Companies", *company_map.keys()]
    selected_scope = st.selectbox(
        "Company Scope",
        options=company_options,
        key="risk_company_scope",
    )
    selected_symbol = company_map.get(selected_scope)

    if not ctx.backend_online:
        empty_overview = compute_risk_overview([])
        render_section_header(
            label="RISK OVERVIEW",
            title="Assessment Coverage & Distribution",
        )
        render_kpi_row(
            [
                {"label": "Assessed Records", "value": "0", "meta": "Backend offline", "pending": True},
                {"label": "Avg Numeric Score", "value": "Not available", "meta": "Backend offline", "pending": True},
                {"label": "High / Critical", "value": "0", "meta": "Backend offline", "pending": True},
                {"label": "Insufficient Data", "value": "0", "meta": "Backend offline", "pending": True},
            ]
        )
        st.plotly_chart(
            build_risk_distribution_chart(selected_scope, empty_overview["distribution"]),
            width="stretch",
            config={"displayModeBar": False},
        )
        render_empty_state(
            eyebrow="BACKEND OFFLINE",
            title="FastAPI Backend Is Currently Unreachable",
            body=(
                "Start the MarketMosaic FastAPI server to inspect persisted news "
                "articles, run explainable risk assessments, and review assessment history."
            ),
            badge_text="Offline Mode",
        )
        return

    _render_overview_section(ctx, selected_symbol, selected_scope)
    _render_article_analysis_and_history(ctx, selected_symbol)
    _render_assessment_explorer(ctx, selected_symbol)
