"""Page 4 — Financial News Sentiment Analysis."""

from __future__ import annotations

from typing import TYPE_CHECKING

import streamlit as st

from components.cards import render_empty_state, render_info_card, render_kpi_row
from components.charts import (
    build_prepared_sentiment_distribution_chart,
    build_prepared_sentiment_trend_chart,
)
from components.layout import (
    render_backend_status_banner,
    render_page_header,
    render_section_header,
)
from config import API_BASE_URL

if TYPE_CHECKING:
    from app import FrontendContext


def render_sentiment_analysis(ctx: FrontendContext) -> None:
    """Render the FinBERT sentiment research interface."""
    render_page_header(
        eyebrow="NLP ANALYTICS · FINBERT PIPELINE",
        title="Sentiment Analysis",
        subtitle=(
            "Domain-adapted financial sentiment scoring across tracked NSE companies, "
            "comparing positive, neutral, and negative coverage probabilities."
        ),
        status_label="FinBERT Engine Pending",
        status_variant="pending",
    )

    render_backend_status_banner(
        backend_online=ctx.backend_online,
        error_message=ctx.backend_error,
        api_url=API_BASE_URL,
    )

    company_options = ["All Tracked Companies"] + [
        f"{c.symbol} — {c.name}" for c in ctx.companies
    ]
    sel_col1, sel_col2 = st.columns([2, 1])
    with sel_col1:
        selected_scope = st.selectbox(
            "Analysis Scope",
            options=company_options,
            key="sentiment_company_scope",
        )
    with sel_col2:
        st.selectbox(
            "Scoring Model",
            options=["ProsusAI/finbert (Planned)"],
            key="sentiment_model_select",
        )

    render_section_header(
        label="SENTIMENT SUMMARY",
        title="Aggregate Polarity Breakdown",
        description=(
            "Metric slots prepared for backend sentiment_results. Zero fabricated "
            "percentages are shown while the NLP pipeline is pending."
        ),
    )

    render_kpi_row(
        [
            {"label": "Positive Sentiment", "value": "—", "meta": "FinBERT pending", "pending": True},
            {"label": "Neutral Sentiment", "value": "—", "meta": "FinBERT pending", "pending": True},
            {"label": "Negative Sentiment", "value": "—", "meta": "FinBERT pending", "pending": True},
            {"label": "Analysed Articles", "value": "0", "meta": "Awaiting news_articles", "pending": True},
        ]
    )

    render_section_header(
        label="DISTRIBUTION & TRENDS",
        title="Sentiment Visualisations",
    )

    chart_col1, chart_col2 = st.columns(2, gap="medium")
    with chart_col1:
        dist_fig = build_prepared_sentiment_distribution_chart(selected_scope)
        st.plotly_chart(dist_fig, width="stretch", config={"displayModeBar": False})
    with chart_col2:
        trend_fig = build_prepared_sentiment_trend_chart(selected_scope)
        st.plotly_chart(trend_fig, width="stretch", config={"displayModeBar": False})

    render_section_header(
        label="COMPANY & ARTICLE BREAKDOWN",
        title="Company Overview & Article-Level Scores",
    )

    render_empty_state(
        eyebrow="NLP PIPELINE STATUS",
        title="Sentiment Results Awaiting News & FinBERT Execution",
        body=(
            "Once news articles are persisted in SQLite and scored by the FinBERT "
            "service, this workspace will populate company-level sentiment tables "
            "and article-level probability cards (positive_score, negative_score, "
            "neutral_score, predicted_sentiment, model_name, analysed_at)."
        ),
        badge_text="sentiment_results Empty / Endpoint Pending",
    )

    c1, c2 = st.columns(2, gap="medium")
    with c1:
        render_info_card(
            title="Company-Level Sentiment Overview",
            body=(
                "Aggregates article polarity counts and mean FinBERT class probabilities "
                "per NSE ticker so investors can inspect shifts in media tone."
            ),
            badge_text="AGGREGATION",
        )
    with c2:
        render_info_card(
            title="Article-Level Probability Cards",
            body=(
                "Displays individual headlines alongside exact three-class FinBERT "
                "confidence scores and model timestamps for complete auditability."
            ),
            badge_text="EXPLAINABILITY",
        )

