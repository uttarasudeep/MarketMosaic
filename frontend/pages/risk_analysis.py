"""Page 5 — Explainable Misinformation Risk Analysis."""

from __future__ import annotations

from typing import TYPE_CHECKING

import streamlit as st

from components.cards import render_empty_state, render_info_card, render_kpi_row
from components.charts import build_prepared_risk_factors_chart
from components.layout import (
    render_backend_status_banner,
    render_integrity_notice,
    render_page_header,
    render_section_header,
)
from config import API_BASE_URL

if TYPE_CHECKING:
    from app import FrontendContext


def render_risk_analysis(ctx: FrontendContext) -> None:
    """Render the explainable misinformation-risk analysis workspace."""
    render_page_header(
        eyebrow="EVIDENCE-LED SIGNAL ANALYSIS",
        title="Misinformation Risk Analysis",
        subtitle=(
            "Structured signal detection to highlight potentially suspicious financial "
            "narratives with transparent contributing factors—never automated accusations."
        ),
        status_label="Risk Engine Under Development",
        status_variant="pending",
    )

    render_backend_status_banner(
        backend_online=ctx.backend_online,
        error_message=ctx.backend_error,
        api_url=API_BASE_URL,
    )

    render_integrity_notice(
        title="Analytical Integrity Safeguard",
        body=(
            "Divergence between news sentiment and stock price movement does NOT prove "
            "misinformation. MarketMosaic never declares an article fake or misleading "
            "without corroborating evidence; all future assessments strictly separate "
            "observed risk signals from editorial conclusions."
        ),
        variant="gold",
    )

    company_options = ["All Tracked Companies"] + [
        f"{c.symbol} — {c.name}" for c in ctx.companies
    ]
    f_col1, f_col2 = st.columns([2, 1.4])
    with f_col1:
        selected_scope = st.selectbox(
            "Company Risk Scope",
            options=company_options,
            key="risk_company_scope",
        )
    with f_col2:
        st.selectbox(
            "Signal Tier Filter",
            options=[
                "All Signal Tiers (Pending)",
                "Low Signal",
                "Moderate Signal",
                "Elevated Signal",
            ],
            key="risk_tier_filter",
        )

    render_section_header(
        label="RISK TELEMETRY",
        title="Assessment Summary",
        description=(
            "Prepared indicators for the risk_assessments table. No synthetic risk "
            "scores or categories are generated."
        ),
    )

    render_kpi_row(
        [
            {"label": "Assessed Articles", "value": "0", "meta": "Awaiting risk engine", "pending": True},
            {"label": "Elevated Signals", "value": "—", "meta": "Pending assessment", "pending": True},
            {"label": "Risk Category", "value": "Pending", "meta": "Low / Moderate / Elevated", "pending": True},
            {"label": "Explainability Mode", "value": "Factor-Led", "meta": "Human verification required", "pending": False},
        ]
    )

    render_section_header(
        label="SIGNAL PROFILE",
        title="Contributing Factor Visualisation",
    )

    risk_fig = build_prepared_risk_factors_chart(selected_scope)
    st.plotly_chart(risk_fig, width="stretch", config={"displayModeBar": False})

    render_section_header(
        label="COMPANY & ARTICLE ASSESSMENTS",
        title="Explainable Risk Dossiers",
    )

    render_empty_state(
        eyebrow="DEVELOPMENT STATUS",
        title="Misinformation Risk Engine Under Development",
        body=(
            "The risk analysis service requires persisted news articles, FinBERT "
            "sentiment outputs, and aligned historical market observations before "
            "computing explainable indicators (risk_score, risk_level, risk_factors, "
            "explanation). Until those backend endpoints are live, all risk scores "
            "remain unpopulated."
        ),
        badge_text="Risk Engine Pending",
    )

    render_section_header(
        label="FRAMEWORK TAXONOMY",
        title="How Observed Signals Are Evaluated",
    )

    c1, c2, c3 = st.columns(3, gap="medium")
    with c1:
        render_info_card(
            title="Source Provenance Checks",
            body=(
                "Evaluates publisher identity, canonical URL integrity, and whether a "
                "claim cites verifiable NSE/BSE exchange filings or primary disclosures."
            ),
            badge_text="SIGNAL 01",
        )
    with c2:
        render_info_card(
            title="Cross-Source Corroboration",
            body=(
                "Flags isolated high-impact claims appearing in a single unverified "
                "channel without corroboration across established financial outlets."
            ),
            badge_text="SIGNAL 02",
        )
    with c3:
        render_info_card(
            title="Sentiment-Market Context",
            body=(
                "Compares extreme sentiment polarity against actual OHLCV return and "
                "volume context as an anomaly prompt for manual reviewer inspection."
            ),
            badge_text="SIGNAL 03",
        )

