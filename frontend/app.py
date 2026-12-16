"""MarketMosaic Streamlit frontend entry point."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import sys

import streamlit as st

# Ensure frontend/ is on sys.path regardless of the working directory used to launch Streamlit.
FRONTEND_ROOT = Path(__file__).resolve().parent
if str(FRONTEND_ROOT) not in sys.path:
    sys.path.insert(0, str(FRONTEND_ROOT))

from api.client import CompanyRecord, MarketMosaicApiClient  # noqa: E402
from components.layout import inject_global_styles  # noqa: E402
from components.navigation import render_sidebar  # noqa: E402
from config import APP_NAME, NAV_ITEMS, REFERENCE_COMPANIES  # noqa: E402
from pages import (  # noqa: E402
    render_dashboard,
    render_news_explorer,
    render_reports,
    render_risk_analysis,
    render_sentiment_analysis,
    render_stock_explorer,
)


@dataclass(frozen=True)
class FrontendContext:
    """Resolved backend connectivity and tracked-company state for a render pass."""

    client: MarketMosaicApiClient
    backend_online: bool
    backend_error: str | None
    health_info: dict[str, str] | None
    companies: list[CompanyRecord]


def load_frontend_context(client: MarketMosaicApiClient | None = None) -> FrontendContext:
    """Query backend health and companies, falling back cleanly if offline."""
    api_client = client or MarketMosaicApiClient()
    health_res = api_client.check_health()
    companies_res = api_client.list_companies()

    if health_res.ok and companies_res.ok and companies_res.data is not None:
        return FrontendContext(
            client=api_client,
            backend_online=True,
            backend_error=None,
            health_info=health_res.data,
            companies=companies_res.data,
        )

    fallback_companies = [CompanyRecord.from_dict(item) for item in REFERENCE_COMPANIES]
    if companies_res.ok and companies_res.data is not None:
        return FrontendContext(
            client=api_client,
            backend_online=True,
            backend_error=None,
            health_info=health_res.data if health_res.ok else None,
            companies=companies_res.data,
        )

    error_detail = companies_res.error or health_res.error
    return FrontendContext(
        client=api_client,
        backend_online=False,
        backend_error=error_detail,
        health_info=None,
        companies=fallback_companies,
    )


PAGE_RENDERERS = {
    "dashboard": render_dashboard,
    "stock_explorer": render_stock_explorer,
    "news_explorer": render_news_explorer,
    "sentiment": render_sentiment_analysis,
    "risk_analysis": render_risk_analysis,
    "reports": render_reports,
}


def main() -> None:
    """Configure Streamlit, render navigation, and dispatch the active page."""
    st.set_page_config(
        page_title=f"{APP_NAME} — Indian Financial Intelligence",
        page_icon="◈",
        layout="wide",
        initial_sidebar_state="expanded",
    )

    inject_global_styles()

    valid_keys = {item.key for item in NAV_ITEMS}
    if "active_page" not in st.session_state:
        query_page = st.query_params.get("page", "dashboard")
        st.session_state["active_page"] = (
            query_page if query_page in valid_keys else "dashboard"
        )

    ctx = load_frontend_context()

    selected_key = render_sidebar(
        active_key=st.session_state["active_page"],
        backend_online=ctx.backend_online,
        health_info=ctx.health_info,
        company_count=len(ctx.companies),
    )

    if selected_key != st.session_state["active_page"]:
        st.session_state["active_page"] = selected_key
        st.query_params["page"] = selected_key
        st.rerun()

    renderer = PAGE_RENDERERS.get(st.session_state["active_page"], render_dashboard)
    renderer(ctx)


if __name__ == "__main__":
    main()

