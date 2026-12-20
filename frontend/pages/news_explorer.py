"""Page 3 — Editorial Financial News Explorer."""

from __future__ import annotations

from datetime import date, timedelta
from typing import TYPE_CHECKING

import streamlit as st

from api.client import (
    DEFAULT_NEWS_INGEST_TIMEOUT_SECONDS,
    DEFAULT_SINGLE_COMPANY_INGEST_TIMEOUT_SECONDS,
    NewsArticleRecord,
)
from components.cards import (
    render_empty_state,
    render_kpi_row,
    render_news_article_card,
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

PAGE_SIZE = 10


def _filter_articles_by_since_date(
    articles: list[NewsArticleRecord],
    since_date: date,
    apply_filter: bool,
) -> list[NewsArticleRecord]:
    """Optionally filter loaded articles by ISO date prefix on `published_at`."""
    if not apply_filter:
        return articles
    since_iso = since_date.isoformat()
    filtered: list[NewsArticleRecord] = []
    for article in articles:
        if not article.published_at:
            continue
        if article.published_at[:10] >= since_iso:
            filtered.append(article)
    return filtered


def render_news_explorer(ctx: FrontendContext) -> None:
    """Render the editorial financial news feed connected to GET /api/news."""
    status_label = (
        "Persisted News Feed · 12h Delayed Free Tier"
        if ctx.backend_online
        else "Backend Offline · News Unavailable"
    )
    status_variant = "online" if ctx.backend_online else "offline"

    render_page_header(
        eyebrow="FINANCIAL MEDIA MONITOR",
        title="News Explorer",
        subtitle=(
            "Curated editorial stream for NSE issuer coverage backed by SQLite "
            "news_articles with URL deduplication, publisher attribution, and "
            "normalized UTC timestamps."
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
        label="FEED FILTERS",
        title="Coverage Query Controls",
        description=(
            "Filter persisted articles by NSE company, headline or snippet text, "
            "and publication date."
        ),
    )

    today = date.today()
    company_map = {f"{c.symbol} — {c.name}": c.symbol for c in ctx.companies}
    company_choices = ["All Tracked Companies", *company_map.keys()]

    f_col1, f_col2, f_col3, f_col4 = st.columns([1.8, 1.8, 1.3, 1.1])
    with f_col1:
        selected_company = st.selectbox(
            "Company Filter",
            options=company_choices,
            key="news_company_filter",
        )
    with f_col2:
        keyword_query = st.text_input(
            "Search Headlines & Snippets",
            placeholder="Search earnings, RBI, deposit...",
            key="news_keyword_search",
        ).strip()
    with f_col3:
        selected_publisher = st.text_input(
            "Publisher Filter",
            placeholder="All publishers (e.g. Mint)",
            key="news_publisher_filter",
        ).strip()
    with f_col4:
        date_window = st.date_input(
            "Published Since",
            value=today - timedelta(days=30),
            max_value=today,
            key="news_since_date",
        )

    apply_date_filter = st.checkbox(
        "Apply 'Published Since' date cutoff (excludes articles without publication dates)",
        value=False,
        key="news_apply_date_filter",
    )

    selected_symbol = company_map.get(selected_company)

    # Reset pagination offset when filter inputs change
    filter_signature = (
        selected_symbol,
        keyword_query,
        selected_publisher,
        date_window.isoformat(),
        apply_date_filter,
    )
    if st.session_state.get("news_filter_signature") != filter_signature:
        st.session_state["news_filter_signature"] = filter_signature
        st.session_state["news_page_index"] = 0

    page_index = int(st.session_state.get("news_page_index", 0))

    if not ctx.backend_online:
        render_section_header(
            label="EDITORIAL FEED",
            title="Persisted Financial Articles",
        )
        render_empty_state(
            eyebrow="BACKEND UNAVAILABLE",
            title="News Feed Unavailable While Backend Is Offline",
            body=(
                "Connect the FastAPI backend to query persisted financial news "
                "articles from SQLite. MarketMosaic never displays fabricated news "
                "or placeholder headlines."
            ),
            badge_text="GET /api/news Offline",
        )
        return

    with st.expander("Controlled News Ingestion (On-Demand GNews Sync)", expanded=False):
        st.caption(
            "Standard GNews free tier enforces 1 request/second, 100 requests/day, "
            "up to 10 articles/request, a 12-hour article delay, and truncated "
            "snippets. Trigger manually only when needed."
        )
        ingest_scope_label = (
            f"Ingest Selected Issuer ({selected_symbol})"
            if selected_symbol
            else "Ingest All 8 Tracked Companies"
        )
        if st.button(ingest_scope_label, key="news_trigger_ingest_btn"):
            ingest_timeout = (
                DEFAULT_SINGLE_COMPANY_INGEST_TIMEOUT_SECONDS
                if selected_symbol
                else DEFAULT_NEWS_INGEST_TIMEOUT_SECONDS
            )
            with st.spinner("Querying GNews sequentially and deduplicating into SQLite..."):
                ingest_res = ctx.client.ingest_news(
                    symbol=selected_symbol,
                    timeout=ingest_timeout,
                )
            if ingest_res.ok and ingest_res.data is not None:
                stats = ingest_res.data
                st.success(
                    f"Ingestion complete ({stats.companies_succeeded}/{stats.companies_queried} "
                    f"companies succeeded): {stats.total_fetched} fetched, "
                    f"{stats.total_valid} valid, {stats.total_rejected} rejected, "
                    f"{stats.total_inserted} inserted, "
                    f"{stats.total_duplicates_skipped} duplicates skipped."
                )
                if stats.companies_failed > 0:
                    failed_details = [
                        f"{item.get('symbol', 'UNKNOWN')} ({item.get('status', 'failed')}: "
                        f"{item.get('error') or 'unknown error'})"
                        for item in stats.company_results
                        if item.get("status") != "ok"
                    ]
                    st.warning(
                        f"Partial ingestion: {stats.companies_failed} company request(s) failed"
                        + (f" — {'; '.join(failed_details)}" if failed_details else ".")
                    )
            else:
                st.error(ingest_res.error or "News ingestion request failed.")

    with st.spinner("Loading persisted financial news from SQLite..."):
        news_res = ctx.client.list_news(
            symbol=selected_symbol,
            q=keyword_query or None,
            publisher=selected_publisher or None,
            limit=PAGE_SIZE,
            offset=page_index * PAGE_SIZE,
        )

    if not news_res.ok or news_res.data is None:
        render_integrity_notice(
            title="Unable to Retrieve Persisted News",
            body=news_res.error or "Backend returned an unexpected error from GET /api/news.",
            variant="warning",
        )
        return

    news_payload = news_res.data
    visible_items = _filter_articles_by_since_date(
        news_payload.items,
        since_date=date_window,
        apply_filter=apply_date_filter,
    )

    render_kpi_row(
        [
            {
                "label": "Matching Persisted Articles",
                "value": str(news_payload.total),
                "meta": "Returned from SQLite news_articles",
                "pending": False,
            },
            {
                "label": "Visible on Page",
                "value": str(len(visible_items)),
                "meta": f"Page {page_index + 1} (up to {PAGE_SIZE} per page)",
                "pending": False,
            },
            {
                "label": "Feed Timeliness",
                "value": "12h Delayed",
                "meta": "Standard GNews free-tier coverage",
                "pending": False,
            },
        ]
    )

    render_section_header(
        label="EDITORIAL FEED",
        title="Persisted Financial Articles",
        description=(
            "Articles are deduplicated by canonical URL. Sentiment and "
            "misinformation-risk evaluations remain separate modules."
        ),
    )

    if news_payload.total == 0:
        has_filters = bool(selected_symbol or keyword_query or selected_publisher)
        if has_filters:
            render_empty_state(
                eyebrow="NO MATCHING ARTICLES",
                title="No Stored Articles Match Your Filters",
                body=(
                    "Adjust the selected company, keyword query, or publisher filter "
                    "to view other persisted articles."
                ),
                badge_text="0 Matches",
            )
        else:
            render_empty_state(
                eyebrow="EMPTY NEWS REPOSITORY",
                title="No Financial News Articles Stored Yet",
                body=(
                    "The news_articles table currently contains 0 records. Use the "
                    "Controlled News Ingestion panel above (or POST /api/news/ingest) "
                    "to fetch and persist articles from GNews."
                ),
                badge_text="0 Persisted Articles",
            )
        return

    if not visible_items:
        render_empty_state(
            eyebrow="DATE CUTOFF APPLIED",
            title="No Articles on This Page Match the Selected Date Cutoff",
            body=(
                f"No articles on page {page_index + 1} have a publication date on or "
                f"after {date_window.isoformat()}. Disable the date cutoff or pick an "
                "earlier date."
            ),
            badge_text="Date Filter Active",
        )
    else:
        for article in visible_items:
            render_news_article_card(article)

    total_pages = max(1, (news_payload.total + PAGE_SIZE - 1) // PAGE_SIZE)
    if news_payload.total > PAGE_SIZE:
        p_col1, p_col2, p_col3 = st.columns([1, 2, 1], vertical_alignment="center")
        with p_col1:
            if st.button(
                "← Previous Page",
                disabled=page_index <= 0,
                key="news_prev_page",
                width="stretch",
            ):
                st.session_state["news_page_index"] = max(0, page_index - 1)
                st.rerun()
        with p_col2:
            st.caption(
                f"Page {page_index + 1} of {total_pages} · {news_payload.total} total articles"
            )
        with p_col3:
            if st.button(
                "Next Page →",
                disabled=(page_index + 1) >= total_pages,
                key="news_next_page",
                width="stretch",
            ):
                st.session_state["news_page_index"] = page_index + 1
                st.rerun()
