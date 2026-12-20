"""Page 1 — MarketMosaic Dashboard / Market Overview."""

from __future__ import annotations

from collections import Counter
from typing import TYPE_CHECKING

import streamlit as st

from api.client import NewsArticleRecord
from components.cards import (
    render_companies_table,
    render_empty_state,
    render_info_card,
    render_kpi_row,
    render_news_article_grid,
)
from components.layout import (
    render_backend_status_banner,
    render_page_header,
    render_section_header,
)
from config import API_BASE_URL, APP_SUBTITLE, APP_TAGLINE, APP_WORDMARK

if TYPE_CHECKING:
    from app import FrontendContext


def _load_dashboard_telemetry(ctx: FrontendContext) -> dict[str, object]:
    """Query existing read endpoints for truthful persisted record counts."""
    telemetry: dict[str, object] = {
        "news_ok": False,
        "news_total": None,
        "recent_news": [],
        "news_counts": None,
        "sentiment_ok": False,
        "sentiment_total": None,
        "risk_ok": False,
        "risk_total": None,
    }
    if not ctx.backend_online:
        return telemetry

    news_res = ctx.client.list_news(limit=100, offset=0)
    if news_res.ok and news_res.data is not None:
        items = news_res.data.items
        total = news_res.data.total
        telemetry["news_ok"] = True
        telemetry["news_total"] = total
        telemetry["recent_news"] = items[:4]
        if total <= len(items):
            counts = Counter(
                item.company_symbol for item in items if item.company_symbol
            )
            telemetry["news_counts"] = {
                c.symbol: counts.get(c.symbol, 0) for c in ctx.companies
            }

    sentiment_res = ctx.client.list_sentiment_results(limit=1, offset=0)
    if sentiment_res.ok and sentiment_res.data is not None:
        telemetry["sentiment_ok"] = True
        telemetry["sentiment_total"] = sentiment_res.data.total

    risk_res = ctx.client.list_risk_assessments(limit=1, offset=0)
    if risk_res.ok and risk_res.data is not None:
        telemetry["risk_ok"] = True
        telemetry["risk_total"] = risk_res.data.total

    return telemetry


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

    telemetry = _load_dashboard_telemetry(ctx)
    news_ok = bool(telemetry["news_ok"])
    news_total = telemetry["news_total"]
    recent_news: list[NewsArticleRecord] = list(telemetry["recent_news"])  # type: ignore[arg-type]
    news_counts: dict[str, int] | None = telemetry["news_counts"]  # type: ignore[assignment]
    sentiment_ok = bool(telemetry["sentiment_ok"])
    sentiment_total = telemetry["sentiment_total"]
    risk_ok = bool(telemetry["risk_ok"])
    risk_total = telemetry["risk_total"]

    render_section_header(
        label="PLATFORM TELEMETRY",
        title="Market & Pipeline Status",
        description=(
            "Live backend connectivity and persisted record counts. Figures reflect "
            "only verified records returned by the FastAPI service."
        ),
    )

    company_meta = (
        "Live records from GET /api/companies"
        if ctx.backend_online
        else "Reference fallback list (backend unreachable)"
    )

    if not ctx.backend_online:
        news_kpi_value = "Offline"
        news_kpi_meta = "Connect backend to query GET /api/news"
        news_kpi_pending = True
    elif news_ok and isinstance(news_total, int):
        news_kpi_value = f"{news_total} Articles"
        news_kpi_meta = "GNews ingestion · persisted articles"
        news_kpi_pending = news_total == 0
    else:
        news_kpi_value = "Unavailable"
        news_kpi_meta = "Unable to retrieve count from GET /api/news"
        news_kpi_pending = True

    if not ctx.backend_online:
        sr_kpi_value = "Offline"
        sr_kpi_meta = "Connect backend to query sentiment & risk history"
        sr_kpi_pending = True
    elif sentiment_ok or risk_ok:
        sent_label = str(sentiment_total) if sentiment_ok else "N/A"
        risk_label = str(risk_total) if risk_ok else "N/A"
        sr_kpi_value = f"{sent_label} / {risk_label}"
        sr_kpi_meta = "FinBERT runs / risk assessments (append-only history)"
        sr_kpi_pending = (
            (not isinstance(sentiment_total, int) or sentiment_total == 0)
            and (not isinstance(risk_total, int) or risk_total == 0)
        )
    else:
        sr_kpi_value = "Unavailable"
        sr_kpi_meta = "Unable to retrieve counts from sentiment & risk APIs"
        sr_kpi_pending = True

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
                "value": "Historical Ready" if ctx.backend_online else "Offline",
                "meta": (
                    "GET /api/market-data & CSV import available"
                    if ctx.backend_online
                    else "Connect backend to query stock_data"
                ),
                "pending": not ctx.backend_online,
            },
            {
                "label": "News Coverage",
                "value": news_kpi_value,
                "meta": news_kpi_meta,
                "pending": news_kpi_pending,
            },
            {
                "label": "Sentiment / Risk Runs",
                "value": sr_kpi_value,
                "meta": sr_kpi_meta,
                "pending": sr_kpi_pending,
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

    render_companies_table(
        filtered,
        is_live_backend=ctx.backend_online,
        news_counts=news_counts,
    )

    render_section_header(
        label="COVERAGE READINESS",
        title="Market Data & Pipeline Availability",
    )

    if ctx.backend_online:
        render_info_card(
            title="Historical OHLCV & Analytics Available",
            body=(
                "Daily historical market bars (Yahoo Finance chart JSON, non-live) "
                "and validated CSV uploads are available via GET /api/market-data "
                "and Stock Explorer. TATAMOTORS maps to TMPV.NS post-demerger."
            ),
            badge_text="HISTORICAL DATA READY",
            badge_variant="online",
        )
    else:
        render_empty_state(
            eyebrow="MARKET DATA OVERVIEW",
            title="Market Data Offline",
            body=(
                "Connect the FastAPI backend to query persisted historical OHLCV "
                "records and backend financial analytics in Stock Explorer."
            ),
            badge_text="Backend Offline",
        )

    news_desc = (
        f"Latest persisted articles from SQLite news_articles ({news_total} total)."
        if ctx.backend_online and news_ok and isinstance(news_total, int)
        else "Recent persisted financial articles from SQLite news_articles."
    )
    render_section_header(
        label="RECENT NEWS ACTIVITY",
        title="Latest Financial Coverage",
        description=news_desc,
    )

    if not ctx.backend_online:
        render_empty_state(
            eyebrow="NEWS INTELLIGENCE",
            title="News Feed Offline",
            body=(
                "Connect the FastAPI backend to display recent persisted articles "
                "from SQLite news_articles. No placeholder headlines are shown."
            ),
            badge_text="Backend Offline",
        )
    elif not news_ok:
        render_empty_state(
            eyebrow="NEWS INTELLIGENCE",
            title="News Coverage Unavailable",
            body=(
                "The backend returned an error while querying GET /api/news. "
                "Check News Explorer or backend logs for details."
            ),
            badge_text="API Error",
        )
    elif recent_news:
        render_news_article_grid(recent_news)
    else:
        render_empty_state(
            eyebrow="NEWS INTELLIGENCE",
            title="No Persisted Articles Yet",
            body=(
                "The news_articles table currently contains 0 records. Open News "
                "Explorer to trigger a controlled GNews sync."
            ),
            badge_text="0 Articles",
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

