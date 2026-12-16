"""Page 3 — Editorial Financial News Explorer."""

from __future__ import annotations

from datetime import date, timedelta
from typing import TYPE_CHECKING

import streamlit as st

from components.cards import render_empty_state, render_info_card
from components.layout import (
    render_backend_status_banner,
    render_page_header,
    render_section_header,
)
from config import API_BASE_URL

if TYPE_CHECKING:
    from app import FrontendContext


def render_news_explorer(ctx: FrontendContext) -> None:
    """Render the editorial financial news aggregation interface."""
    render_page_header(
        eyebrow="FINANCIAL MEDIA MONITOR",
        title="News Explorer",
        subtitle=(
            "Curated editorial stream for NSE issuer coverage with strict URL "
            "deduplication, publisher attribution, and publication timestamps."
        ),
        status_label="News Ingestion Pending",
        status_variant="pending",
    )

    render_backend_status_banner(
        backend_online=ctx.backend_online,
        error_message=ctx.backend_error,
        api_url=API_BASE_URL,
    )

    render_section_header(
        label="FEED FILTERS",
        title="Coverage Query Controls",
        description="Filter criteria prepared for company-specific financial articles.",
    )

    today = date.today()
    company_choices = ["All Tracked Companies"] + [
        f"{c.symbol} — {c.name}" for c in ctx.companies
    ]

    f_col1, f_col2, f_col3, f_col4 = st.columns([1.8, 1.8, 1.3, 1.2])
    with f_col1:
        selected_company = st.selectbox(
            "Company Filter",
            options=company_choices,
            key="news_company_filter",
        )
    with f_col2:
        keyword_query = st.text_input(
            "Search Headlines & Snippets",
            placeholder="Search earnings, RBI, guidance...",
            key="news_keyword_search",
        ).strip()
    with f_col3:
        selected_publisher = st.selectbox(
            "Publisher",
            options=["All Publishers (Pending)"],
            key="news_publisher_filter",
        )
    with f_col4:
        date_window = st.date_input(
            "Published Since",
            value=today - timedelta(days=14),
            max_value=today,
            key="news_since_date",
        )

    filter_summary = (
        f"Active filter scope: {selected_company} | Publisher: {selected_publisher} | "
        f"From: {date_window.isoformat()}"
    )
    if keyword_query:
        filter_summary += f" | Query: '{keyword_query}'"
    st.caption(filter_summary)

    render_section_header(
        label="EDITORIAL FEED",
        title="Persisted Financial Articles",
    )

    render_empty_state(
        eyebrow="AWAITING NEWS INTEGRATION",
        title="No Financial News Articles Available",
        body=(
            "The backend currently manages tracked companies and OHLCV CSV imports; "
            "a financial news retrieval endpoint (such as the planned GNews adapter "
            "populating news_articles) is not yet implemented. MarketMosaic never "
            "generates synthetic headlines, summaries, or source links."
        ),
        badge_text="GET /api/news Pending",
    )

    render_section_header(
        label="ARTICLE DOSSIER SPECIFICATION",
        title="Planned Editorial Card Structure",
        description="Schema fields enforced once backend news ingestion is connected.",
    )

    c1, c2 = st.columns(2, gap="medium")
    with c1:
        render_info_card(
            title="Attribution & Provenance",
            body=(
                "Each article entry displays the verified publisher name, ISO-8601 "
                "publication timestamp (published_at), collection timestamp, and a "
                "direct canonical source link (article_url) deduplicated in SQLite."
            ),
            badge_text="PROVENANCE",
        )
    with c2:
        render_info_card(
            title="Editorial Headline & Snippet",
            body=(
                "Articles render headline and provider-supplied summary snippets "
                "without claiming full-text bodies unless legitimately available, "
                "linked to matched NSE symbols for downstream FinBERT analysis."
            ),
            badge_text="DISCLOSURE",
        )

