"""Deep Burgundy sidebar navigation shell with live backend telemetry."""

from __future__ import annotations

import html

import streamlit as st

from config import APP_TAGLINE, APP_WORDMARK, NAV_ITEMS


def render_sidebar(
    active_key: str,
    backend_online: bool,
    health_info: dict[str, str] | None,
    company_count: int,
    stock_feed_status: tuple[str, str] | None = None,
    nlp_status: tuple[str, str] | None = None,
) -> str:
    """Render the persistent burgundy sidebar and return the selected page key."""
    selected_key = active_key

    with st.sidebar:
        st.markdown(
            f"""
            <div class="mm-sidebar-brand">
                <div class="mm-sidebar-wordmark">{html.escape(APP_WORDMARK)}</div>
                <div class="mm-sidebar-tagline">{html.escape(APP_TAGLINE)}</div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        st.markdown(
            '<div class="mm-sidebar-section-label">Intelligence Workspace</div>',
            unsafe_allow_html=True,
        )

        for item in NAV_ITEMS:
            is_active = item.key == active_key
            button_label = f"{item.glyph}  {item.title}"
            if st.button(
                button_label,
                key=f"nav_btn_{item.key}",
                type="primary" if is_active else "secondary",
                width="stretch",
                help=item.subtitle,
            ):
                selected_key = item.key

        backend_dot = "mm-dot-online" if backend_online else "mm-dot-offline"
        backend_text = "Online" if backend_online else "Offline"
        version_text = (
            f"v{health_info.get('version', '0.1.0')}"
            if backend_online and health_info
            else "Fallback"
        )
        universe_label = f"{company_count} NSE" if company_count > 0 else "Unavailable"

        # Honestly distinguish runtime availability without hardcoding "Connected"
        # for downstream data providers or exposing environment variables.
        default_stock_label, default_stock_variant = (
            ("Available", "online") if backend_online else ("Unavailable", "offline")
        )
        default_nlp_label, default_nlp_variant = (
            ("Available", "online") if backend_online else ("Unavailable", "offline")
        )
        stock_label, stock_variant = stock_feed_status or (
            default_stock_label,
            default_stock_variant,
        )
        nlp_label, nlp_variant = nlp_status or (
            default_nlp_label,
            default_nlp_variant,
        )
        stock_dot = f"mm-dot-{html.escape(stock_variant)}"
        nlp_dot = f"mm-dot-{html.escape(nlp_variant)}"

        st.markdown(
            f"""
            <div class="mm-sidebar-status-box">
                <div class="mm-sidebar-section-label" style="margin-top:0;">
                    System Status
                </div>
                <div class="mm-sidebar-status-row">
                    <span class="mm-sidebar-status-key">FastAPI Backend</span>
                    <span class="mm-sidebar-status-val"><span class="mm-dot {backend_dot}"></span>{html.escape(backend_text)}</span>
                </div>
                <div class="mm-sidebar-status-row">
                    <span class="mm-sidebar-status-key">API Version</span>
                    <span class="mm-sidebar-status-val">{html.escape(version_text)}</span>
                </div>
                <div class="mm-sidebar-status-row">
                    <span class="mm-sidebar-status-key">Tracked Universe</span>
                    <span class="mm-sidebar-status-val">{html.escape(universe_label)}</span>
                </div>
                <div class="mm-sidebar-status-row">
                    <span class="mm-sidebar-status-key">Stock Feed</span>
                    <span class="mm-sidebar-status-val"><span class="mm-dot {stock_dot}"></span>{html.escape(stock_label)}</span>
                </div>
                <div class="mm-sidebar-status-row">
                    <span class="mm-sidebar-status-key">News &amp; NLP</span>
                    <span class="mm-sidebar-status-val"><span class="mm-dot {nlp_dot}"></span>{html.escape(nlp_label)}</span>
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

    return selected_key

