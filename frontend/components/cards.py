"""Reusable editorial cards, KPI strips, company dossiers, and empty states."""

from __future__ import annotations

import html
from typing import Any

import streamlit as st

from api.client import CompanyRecord, NewsArticleRecord


def render_kpi_row(metrics: list[dict[str, Any]]) -> None:
    """Render a horizontal strip of Soft Ivory KPI cards using Streamlit columns."""
    if not metrics:
        return

    columns = st.columns(len(metrics), gap="medium")
    for col, item in zip(columns, metrics):
        label = html.escape(str(item.get("label", "")))
        value = html.escape(str(item.get("value", "—")))
        meta = html.escape(str(item.get("meta", "")))
        is_pending = bool(item.get("pending", False))
        value_class = "mm-kpi-value mm-kpi-value-pending" if is_pending else "mm-kpi-value"

        with col:
            st.markdown(
                f"""
                <div class="mm-kpi-card">
                    <div class="mm-kpi-label">{label}</div>
                    <div class="{value_class}">{value}</div>
                    <div class="mm-kpi-meta">{meta}</div>
                </div>
                """,
                unsafe_allow_html=True,
            )


def render_empty_state(
    eyebrow: str,
    title: str,
    body: str,
    badge_text: str | None = None,
) -> None:
    """Render an honest, refined empty-state container when backend data is pending."""
    safe_eyebrow = html.escape(eyebrow)
    safe_title = html.escape(title)
    safe_body = html.escape(body)
    badge_html = (
        f'<div style="margin-top:0.85rem;"><span class="mm-badge mm-badge-pending">'
        f"{html.escape(badge_text)}</span></div>"
        if badge_text
        else ""
    )

    st.markdown(
        f"""
        <div class="mm-empty-state">
            <div class="mm-empty-eyebrow">{safe_eyebrow}</div>
            <h3 class="mm-empty-title">{safe_title}</h3>
            <p class="mm-empty-body">{safe_body}</p>
            {badge_html}
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_info_card(
    title: str,
    body: str,
    badge_text: str | None = None,
    badge_variant: str = "burgundy",
) -> None:
    """Render a Soft Ivory editorial information card."""
    safe_title = html.escape(title)
    safe_body = html.escape(body)
    badge_html = ""
    if badge_text:
        badge_html = (
            f'<div style="margin-bottom:0.5rem;">'
            f'<span class="mm-badge mm-badge-{html.escape(badge_variant)}">'
            f"{html.escape(badge_text)}</span></div>"
        )

    st.markdown(
        f"""
        <div class="mm-card">
            {badge_html}
            <h3 class="mm-card-title">{safe_title}</h3>
            <p class="mm-card-body">{safe_body}</p>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_company_dossier(company: CompanyRecord, is_live_backend: bool) -> None:
    """Render a compact institutional dossier header for a selected company."""
    source_label = "Synced via FastAPI SQLite" if is_live_backend else "Offline Reference Universe"
    badge_variant = "online" if is_live_backend else "pending"
    sector = company.sector or "Unclassified"

    st.markdown(
        f"""
        <div class="mm-dossier">
            <div class="mm-header-top-row" style="margin-bottom:0.15rem;">
                <span class="mm-eyebrow">SELECTED ISSUER DOSSIER</span>
                <span class="mm-badge mm-badge-{badge_variant}">{html.escape(source_label)}</span>
            </div>
            <h2 class="mm-section-title" style="font-size:1.75rem;">
                {html.escape(company.name)}
            </h2>
            <div class="mm-dossier-grid">
                <div>
                    <div class="mm-dossier-field-label">Ticker Symbol</div>
                    <div class="mm-dossier-field-val">{html.escape(company.symbol)}</div>
                </div>
                <div>
                    <div class="mm-dossier-field-label">Exchange</div>
                    <div class="mm-dossier-field-val">{html.escape(company.exchange)}</div>
                </div>
                <div>
                    <div class="mm-dossier-field-label">Sector</div>
                    <div class="mm-dossier-field-val" style="font-family:var(--mm-font-sans);">
                        {html.escape(sector)}
                    </div>
                </div>
                <div>
                    <div class="mm-dossier-field-label">Registry ID</div>
                    <div class="mm-dossier-field-val">#{company.id}</div>
                </div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_companies_table(
    companies: list[CompanyRecord],
    is_live_backend: bool,
    news_counts: dict[str, int] | None = None,
) -> None:
    """Render the tracked Indian equity universe in an institutional editorial table."""
    if not companies:
        render_empty_state(
            eyebrow="COMPANY REGISTRY",
            title="No Tracked Companies Returned",
            body="The backend responded with an empty company list.",
            badge_text="0 Records",
        )
        return

    rows_html: list[str] = []
    for company in companies:
        sector = html.escape(company.sector or "Unclassified")
        if not is_live_backend:
            availability_label = "Reference Only · Backend Offline"
            badge_cls = "mm-badge-pending"
        elif news_counts is not None and company.symbol in news_counts:
            count = news_counts[company.symbol]
            availability_label = f"{count} News · OHLCV Pending"
            badge_cls = "mm-badge-burgundy" if count > 0 else "mm-badge-pending"
        else:
            availability_label = "Registered · OHLCV Pending"
            badge_cls = "mm-badge-burgundy"
        rows_html.append(
            "<tr>"
            f'<td class="mm-mono" style="color:var(--mm-muted-taupe);">#{company.id}</td>'
            f'<td style="font-weight:600;">{html.escape(company.name)}</td>'
            f'<td><span class="mm-ticker-pill">{html.escape(company.symbol)}</span></td>'
            f'<td class="mm-mono">{html.escape(company.exchange)}</td>'
            f"<td>{sector}</td>"
            f'<td><span class="mm-badge {badge_cls}">{html.escape(availability_label)}</span></td>'
            "</tr>"
        )

    table_html = (
        '<div class="mm-table-wrap">'
        '<table class="mm-table">'
        "<thead><tr>"
        "<th>ID</th>"
        "<th>Company Name</th>"
        "<th>Symbol</th>"
        "<th>Exchange</th>"
        "<th>Sector</th>"
        "<th>Data Availability</th>"
        "</tr></thead>"
        f"<tbody>{''.join(rows_html)}</tbody>"
        "</table>"
        "</div>"
    )
    st.markdown(table_html, unsafe_allow_html=True)


def _format_display_timestamp(raw_ts: str | None) -> str:
    """Format an ISO-8601 timestamp concisely for editorial news cards."""
    if not raw_ts or not raw_ts.strip():
        return "Unavailable"
    cleaned = raw_ts.strip()
    return cleaned.replace("T", " ").replace("Z", " UTC")


def build_news_article_card_html(article: NewsArticleRecord) -> str:
    """Build the HTML markup for an editorial financial news article card."""
    symbol = article.company_symbol or "NSE"
    company_name = article.company_name or "Tracked Issuer"
    publisher = article.publisher or "Publisher Unavailable"
    published_label = _format_display_timestamp(article.published_at)
    collected_label = _format_display_timestamp(article.collected_at)
    snippet = (
        article.content
        if article.content and article.content.strip()
        else "No article snippet provided by source."
    )

    safe_url = article.article_url.strip()
    link_html = ""
    if safe_url.lower().startswith(("http://", "https://")):
        escaped_url = html.escape(safe_url, quote=True)
        link_html = (
            f'<a class="mm-news-source-link" href="{escaped_url}" '
            f'target="_blank" rel="noopener noreferrer">Read Original Source ↗</a>'
        )

    return (
        '<article class="mm-news-card">'
        '<div class="mm-news-meta-row">'
        '<div class="mm-news-company-group">'
        f'<span class="mm-ticker-pill">{html.escape(symbol)}</span>'
        f'<span class="mm-news-company-name">{html.escape(company_name)}</span>'
        "</div>"
        f'<span class="mm-news-publisher">{html.escape(publisher)}</span>'
        "</div>"
        f'<h3 class="mm-news-headline">{html.escape(article.headline)}</h3>'
        f'<p class="mm-news-snippet">{html.escape(snippet)}</p>'
        '<div class="mm-news-footer">'
        '<span class="mm-news-timestamps">'
        f"Published: {html.escape(published_label)} &nbsp;|&nbsp; Collected: {html.escape(collected_label)}"
        "</span>"
        f"{link_html}"
        "</div>"
        "</article>"
    )


def render_news_article_card(article: NewsArticleRecord) -> None:
    """Render a single full-width editorial financial news article card."""
    st.markdown(build_news_article_card_html(article), unsafe_allow_html=True)


def render_news_article_grid(articles: list[NewsArticleRecord]) -> None:
    """Render editorial news cards in a responsive two-column grid."""
    if not articles:
        return
    cards_html = "".join(build_news_article_card_html(article) for article in articles)
    st.markdown(f'<div class="mm-news-grid">{cards_html}</div>', unsafe_allow_html=True)

