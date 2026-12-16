"""Shared layout helpers, CSS injection, page headers, and editorial notices."""

from __future__ import annotations

import html

import streamlit as st

from config import COLORS, STYLES_PATH


def inject_global_styles() -> None:
    """Load the centralized MarketMosaic CSS stylesheet into the Streamlit page."""
    if STYLES_PATH.is_file():
        css_text = STYLES_PATH.read_text(encoding="utf-8")
        st.markdown(f"<style>{css_text}</style>", unsafe_allow_html=True)


def render_page_header(
    title: str,
    subtitle: str,
    eyebrow: str = "MARKETMOSAIC INTELLIGENCE",
    status_label: str | None = None,
    status_variant: str = "pending",
) -> None:
    """Render an institutional editorial page header with an Antique Gold accent."""
    safe_eyebrow = html.escape(eyebrow)
    safe_title = html.escape(title)
    safe_subtitle = html.escape(subtitle)

    badge_html = ""
    if status_label:
        safe_badge = html.escape(status_label)
        badge_class = f"mm-badge mm-badge-{html.escape(status_variant)}"
        badge_html = f'<span class="{badge_class}">{safe_badge}</span>'

    st.markdown(
        f"""
        <header class="mm-page-header">
            <div class="mm-header-top-row">
                <span class="mm-eyebrow">{safe_eyebrow}</span>
                {badge_html}
            </div>
            <h1 class="mm-page-title">{safe_title}</h1>
            <p class="mm-page-subtitle">{safe_subtitle}</p>
            <div class="mm-gold-accent"></div>
        </header>
        """,
        unsafe_allow_html=True,
    )


def render_section_header(
    label: str,
    title: str,
    description: str | None = None,
) -> None:
    """Render a consistent uppercase section eyebrow and Cormorant Garamond heading."""
    safe_label = html.escape(label)
    safe_title = html.escape(title)
    desc_html = (
        f'<p class="mm-section-desc">{html.escape(description)}</p>'
        if description
        else ""
    )
    st.markdown(
        f"""
        <div class="mm-section-header">
            <div class="mm-section-label">{safe_label}</div>
            <h2 class="mm-section-title">{safe_title}</h2>
            {desc_html}
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_backend_status_banner(
    backend_online: bool,
    error_message: str | None,
    api_url: str,
) -> None:
    """Show a non-crashing diagnostic banner when the FastAPI backend is unreachable."""
    if backend_online:
        return

    safe_url = html.escape(api_url)
    safe_err = html.escape(
        error_message or f"Unable to connect to FastAPI backend at {api_url}."
    )
    st.markdown(
        f"""
        <div class="mm-notice mm-notice-warning" role="status">
            <div class="mm-notice-title">Backend Connection Unavailable</div>
            <div class="mm-notice-body">
                {safe_err} Running in standalone UI mode with the eight reference NSE
                companies for layout continuity. Live company registry queries and CSV
                ingestion require the FastAPI service at
                <span class="mm-mono" style="color:{COLORS['deep_burgundy']};">{safe_url}</span>.
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_integrity_notice(
    title: str,
    body: str,
    variant: str = "gold",
) -> None:
    """Render an editorial callout box for provenance or analytical integrity notes."""
    safe_title = html.escape(title)
    safe_body = html.escape(body)
    variant_class = "mm-notice-gold" if variant == "gold" else "mm-notice-warning"
    st.markdown(
        f"""
        <div class="mm-notice {variant_class}">
            <div class="mm-notice-title">{safe_title}</div>
            <div class="mm-notice-body">{safe_body}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )

