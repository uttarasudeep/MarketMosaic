"""Page 2 — Stock Explorer for company OHLCV research and CSV ingestion."""

from __future__ import annotations

from datetime import date, timedelta
from typing import TYPE_CHECKING

import streamlit as st

from components.cards import (
    render_company_dossier,
    render_empty_state,
    render_kpi_row,
)
from components.charts import (
    build_prepared_price_chart,
    build_prepared_volume_chart,
)
from components.layout import (
    render_backend_status_banner,
    render_page_header,
    render_section_header,
)
from config import API_BASE_URL

if TYPE_CHECKING:
    from app import FrontendContext


def _resolve_preset_dates(preset: str, today: date) -> tuple[date, date]:
    """Compute default start/end dates for common equity observation horizons."""
    days_map = {
        "1M": 30,
        "3M": 90,
        "6M": 180,
        "1Y": 365,
    }
    lookback = days_map.get(preset, 90)
    return today - timedelta(days=lookback), today


def render_stock_explorer(ctx: FrontendContext) -> None:
    """Render the Stock Explorer research workspace."""
    render_page_header(
        eyebrow="EQUITY RESEARCH · OHLCV ANALYTICS",
        title="Stock Explorer",
        subtitle=(
            "Inspect NSE issuer profiles, configure historical analysis windows, and "
            "ingest validated OHLCV CSV datasets into the backend database."
        ),
        status_label="CSV Upload Active · Historical GET Pending",
        status_variant="pending",
    )

    render_backend_status_banner(
        backend_online=ctx.backend_online,
        error_message=ctx.backend_error,
        api_url=API_BASE_URL,
    )

    if not ctx.companies:
        render_empty_state(
            eyebrow="ISSUER SELECTION",
            title="No Companies Available",
            body="Connect to the backend or verify tracked companies to inspect stock charts.",
            badge_text="0 Companies",
        )
        return

    today = date.today()
    sel_col1, sel_col2, sel_col3, sel_col4 = st.columns([2.2, 1.0, 1.1, 1.1])
    with sel_col1:
        company_options = {f"{c.symbol} — {c.name}": c for c in ctx.companies}
        selected_label = st.selectbox(
            "Select Tracked Company",
            options=list(company_options.keys()),
            key="stock_explorer_company",
        )
        selected_company = company_options[selected_label]

    with sel_col2:
        horizon = st.selectbox(
            "Horizon",
            options=["1M", "3M", "6M", "1Y", "Custom"],
            index=1,
            key="stock_explorer_horizon",
        )

    preset_start, preset_end = _resolve_preset_dates(horizon, today)
    with sel_col3:
        start_date = st.date_input(
            "From Date",
            value=preset_start,
            max_value=today,
            key=f"stock_start_{horizon}",
        )
    with sel_col4:
        end_date = st.date_input(
            "To Date",
            value=preset_end,
            max_value=today,
            key=f"stock_end_{horizon}",
        )

    if start_date > end_date:
        st.warning("Start date cannot be after end date. Adjust the observation window.")

    render_company_dossier(selected_company, is_live_backend=ctx.backend_online)

    render_section_header(
        label="SESSION METRICS",
        title="OHLCV Summary Strip",
        description=(
            "Prepared financial metric slots. Values populate exclusively from verified "
            "backend stock records."
        ),
    )

    render_kpi_row(
        [
            {"label": "Open (₹)", "value": "—", "meta": "Pending GET endpoint", "pending": True},
            {"label": "High (₹)", "value": "—", "meta": "Pending GET endpoint", "pending": True},
            {"label": "Low (₹)", "value": "—", "meta": "Pending GET endpoint", "pending": True},
            {"label": "Close (₹)", "value": "—", "meta": "Pending GET endpoint", "pending": True},
            {"label": "Volume", "value": "—", "meta": "Pending GET endpoint", "pending": True},
            {"label": "Movement (%)", "value": "—", "meta": "Pending GET endpoint", "pending": True},
        ]
    )

    render_section_header(
        label="MARKET VISUALISATION",
        title="Price & Volume Charts",
        description=(
            "Interactive Plotly containers configured for historical OHLCV bars and "
            "traded share volume."
        ),
    )

    render_empty_state(
        eyebrow="DATA AVAILABILITY NOTICE",
        title=f"Historical Stock Retrieval Pending for {selected_company.symbol}",
        body=(
            "The backend currently exposes POST /api/market-data/import for validated "
            "CSV ingestion, while a GET endpoint for querying persisted stock_data rows "
            "has not yet been implemented. In accordance with MarketMosaic's zero-fabrication "
            "policy, no simulated prices are plotted."
        ),
        badge_text="Awaiting GET /api/market-data Endpoint",
    )

    price_fig = build_prepared_price_chart(
        symbol=selected_company.symbol,
        start_date=start_date.isoformat(),
        end_date=end_date.isoformat(),
    )
    st.plotly_chart(price_fig, width="stretch", config={"displayModeBar": True})

    volume_fig = build_prepared_volume_chart(
        symbol=selected_company.symbol,
        start_date=start_date.isoformat(),
        end_date=end_date.isoformat(),
    )
    st.plotly_chart(volume_fig, width="stretch", config={"displayModeBar": True})

    render_section_header(
        label="BACKEND INGESTION UTILITY",
        title="Upload OHLCV CSV Data",
        description=(
            "Submit a UTF-8 CSV file (columns: symbol, recorded_at, open, high, low, "
            "close, volume) to the live POST /api/market-data/import endpoint."
        ),
    )

    with st.expander("Open CSV Ingestion Form (POST /api/market-data/import)", expanded=False):
        if not ctx.backend_online:
            st.info(
                "Backend is currently offline. Start the FastAPI server to enable "
                "CSV market-data ingestion."
            )

        up_col1, up_col2 = st.columns(2)
        with up_col1:
            data_source = st.text_input(
                "Data Source Provenance",
                value="nse_historical_csv",
                help="Origin label stored on every imported row (e.g. nse_bhavcopy, yfinance).",
                key="csv_data_source",
            )
        with up_col2:
            data_type = st.selectbox(
                "Data Timeliness Tier",
                options=["historical", "delayed", "live"],
                index=0,
                help="Enforced by SQLite CHECK constraint on stock_data.data_type.",
                key="csv_data_type",
            )

        uploaded_csv = st.file_uploader(
            "Choose OHLCV CSV File (max 5 MB)",
            type=["csv"],
            key="stock_csv_uploader",
        )

        submit_disabled = (not ctx.backend_online) or (uploaded_csv is None)
        if st.button(
            "Import CSV to Backend",
            disabled=submit_disabled,
            key="submit_csv_import_btn",
        ):
            if uploaded_csv is not None:
                with st.spinner("Validating and importing OHLCV rows..."):
                    import_res = ctx.client.import_market_data_csv(
                        filename=uploaded_csv.name,
                        file_bytes=uploaded_csv.getvalue(),
                        data_source=data_source,
                        data_type=data_type,
                    )
                if import_res.ok and import_res.data is not None:
                    summary = import_res.data
                    st.success(
                        f"CSV processed: {summary.get('inserted_count', 0)} inserted, "
                        f"{summary.get('skipped_count', 0)} duplicates skipped, "
                        f"{summary.get('rejected_count', 0)} rejected."
                    )
                    rejected_rows = summary.get("rejected_rows") or []
                    if rejected_rows:
                        st.dataframe(rejected_rows, width="stretch")
                else:
                    st.error(import_res.error or "CSV import failed.")

