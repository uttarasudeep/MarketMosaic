"""Page 1 — MarketMosaic Dashboard / Market Overview."""

from __future__ import annotations

from typing import TYPE_CHECKING

import streamlit as st

from components.cards import (
    render_companies_table,
    render_empty_state,
    render_info_card,
    render_kpi_row,
)
from components.layout import (
    render_backend_status_banner,
    render_page_header,
    render_section_header,
)
from config import API_BASE_URL, APP_SUBTITLE, APP_TAGLINE, APP_WORDMARK

if TYPE_CHECKING:
    from app import FrontendContext


def render_dashboard(ctx: FrontendContext) -> None:
    """Render the landing Market Overview dashboard."""
    status_label = "Backend Connected" if ctx.backend_online else "Backend Offline · Fallback View"
    status_variant = "online" if ctx.backend_online else "offline"

    render_page_header(
        eyebrow=f"{APP_WORDMARK} · {APP_SUBTITLE}",
        title="Market Overview",
        subtitle=(
            f"{APP_TAGLINE} Institutional coverage workspace for NSE-listed Indian "
            "equities, combining verified market history, financial media provenance, "
            "and explainable misinformation-risk indicators."
        ),
        status_label=status_label,
        status_variant=status_variant,
    )

    render_backend_status_banner(
        backend_online=ctx.backend_online,
        error_message=ctx.backend_error,
        api_url=API_BASE_URL,
    )

    render_section_header(
        label="PLATFORM TELEMETRY",
        title="Market & Pipeline Status",
        description=(
            "Live backend connectivity and module readiness. Figures reflect only "
            "verified records returned by the FastAPI service."
        ),
    )

    company_meta = (
        "Live records from GET /api/companies"
        if ctx.backend_online
        else "Reference fallback list (backend unreachable)"
    )

    render_kpi_row(
        [
            {
                "label": "Tracked Companies",
                "value": str(len(ctx.companies)),
                "meta": company_meta,
                "pending": False,
            },
            {
                "label": "Stock Data Feed",
                "value": "CSV Import Ready",
                "meta": "POST /api/market-data/import active; historical GET pending",
                "pending": True,
            },
            {
                "label": "News Coverage",
                "value": "Pending",
                "meta": "GNews ingestion adapter awaiting backend integration",
                "pending": True,
            },
            {
                "label": "Sentiment & Risk",
                "value": "Pending",
                "meta": "FinBERT & explainable risk scoring await persisted articles",
                "pending": True,
            },
        ]
    )

    render_section_header(
        label="TRACKED UNIVERSE",
        title="Indian Equity Coverage",
        description=(
            "Eight foundational NSE-listed companies across Banking, Information "
            "Technology, Energy, Automotive, FMCG, and Healthcare."
        ),
    )

    sectors = sorted({c.sector for c in ctx.companies if c.sector})
    filter_col1, filter_col2 = st.columns([2, 3])
    with filter_col1:
        selected_sector = st.selectbox(
            "Filter by Sector",
            options=["All Sectors", *sectors],
            index=0,
            key="dashboard_sector_filter",
        )
    with filter_col2:
        search_text = st.text_input(
            "Filter by Name or Symbol",
            placeholder="e.g. HDFCBANK, Infosys...",
            key="dashboard_company_search",
        ).strip().lower()

    filtered = ctx.companies
    if selected_sector != "All Sectors":
        filtered = [c for c in filtered if c.sector == selected_sector]
    if search_text:
        filtered = [
            c
            for c in filtered
            if search_text in c.name.lower() or search_text in c.symbol.lower()
        ]

    render_companies_table(filtered, is_live_backend=ctx.backend_online)

    render_section_header(
        label="DATA STREAMS",
        title="Recent Activity & Coverage Readiness",
    )

    left_col, right_col = st.columns(2, gap="medium")
    with left_col:
        render_empty_state(
            eyebrow="MARKET DATA OVERVIEW",
            title="Recent Market Activity Pending",
            body=(
                "Historical OHLCV records are not yet exposed over a backend GET "
                "endpoint. Use Stock Explorer to inspect issuer dossiers or upload "
                "validated OHLCV CSV files directly via POST /api/market-data/import."
            ),
            badge_text="Retrieval Endpoint Pending",
        )
    with right_col:
        render_empty_state(
            eyebrow="NEWS INTELLIGENCE",
            title="Financial News Aggregation Pending",
            body=(
                "News headlines, publisher metadata, and article URLs will appear here "
                "once the GNews ingestion pipeline populates the news_articles table. "
                "No placeholder articles are displayed."
            ),
            badge_text="News Adapter Pending",
        )

    render_section_header(
        label="RESEARCH PRINCIPLES",
        title="Platform Information & Data Integrity",
    )

    c1, c2, c3 = st.columns(3, gap="medium")
    with c1:
        render_info_card(
            title="Explicit Data Provenance",
            body=(
                "Every stored market observation records its origin (data_source), "
                "collection timestamp, and timeliness tier (historical, delayed, or live)."
            ),
            badge_text="PROVENANCE",
        )
    with c2:
        render_info_card(
            title="Zero Synthetic Metrics",
            body=(
                "MarketMosaic never invents stock prices, trading volumes, news items, "
                "or NLP scores. Unavailable data is always disclosed transparently."
            ),
            badge_text="INTEGRITY",
        )
    with c3:
        render_info_card(
            title="Evidence-Led Risk Review",
            body=(
                "Divergence between news sentiment and equity movement is surfaced as an "
                "analytical signal for verification—never proof of misinformation."
            ),
            badge_text="METHODOLOGY",
        )

