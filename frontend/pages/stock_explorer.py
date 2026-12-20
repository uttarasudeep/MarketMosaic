"""Page 2 — Stock Explorer for company OHLCV research, analytics, and CSV ingestion."""

from __future__ import annotations

from datetime import date, timedelta
from typing import TYPE_CHECKING, Any

import streamlit as st

from api.client import CompanyAnalyticsRecord, StockObservationRecord
from components.cards import (
    render_company_dossier,
    render_empty_state,
    render_kpi_row,
)
from components.charts import (
    build_prepared_price_chart,
    build_prepared_volume_chart,
    build_price_chart,
    build_volume_chart,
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


def _fmt_inr(value: float | None) -> str:
    return f"₹{value:,.2f}" if value is not None else "—"


def _fmt_pct(value: float | None) -> str:
    return f"{value:+.2f}%" if value is not None else "—"


def _fmt_vol(value: int | float | None) -> str:
    if value is None:
        return "—"
    return f"{int(round(value)):,}"


def _render_ohlcv_kpis(
    latest_bar: StockObservationRecord | None,
    analytics: CompanyAnalyticsRecord | None,
    empty_meta: str,
) -> None:
    """Render the six-column OHLCV session KPI strip."""
    if latest_bar is None:
        render_kpi_row(
            [
                {"label": "Open (₹)", "value": "—", "meta": empty_meta, "pending": True},
                {"label": "High (₹)", "value": "—", "meta": empty_meta, "pending": True},
                {"label": "Low (₹)", "value": "—", "meta": empty_meta, "pending": True},
                {"label": "Close (₹)", "value": "—", "meta": empty_meta, "pending": True},
                {"label": "Volume", "value": "—", "meta": empty_meta, "pending": True},
                {"label": "Daily Return", "value": "—", "meta": empty_meta, "pending": True},
            ]
        )
        return

    latest_date = latest_bar.recorded_at[:10]
    price_metrics = analytics.price_metrics if analytics else {}
    daily_return_pct = price_metrics.get("daily_return_pct")
    render_kpi_row(
        [
            {"label": "Open (₹)", "value": _fmt_inr(latest_bar.open_price), "meta": f"Session {latest_date}"},
            {"label": "High (₹)", "value": _fmt_inr(latest_bar.high_price), "meta": f"Session {latest_date}"},
            {"label": "Low (₹)", "value": _fmt_inr(latest_bar.low_price), "meta": f"Session {latest_date}"},
            {"label": "Close (₹)", "value": _fmt_inr(latest_bar.close_price), "meta": f"{latest_bar.data_type.title()}"},
            {"label": "Volume", "value": _fmt_vol(latest_bar.volume), "meta": "Shares traded"},
            {
                "label": "Daily Return",
                "value": _fmt_pct(daily_return_pct),
                "meta": "Full-series latest session" if analytics else "Analytics unavailable",
                "pending": daily_return_pct is None,
            },
        ]
    )


def _render_analytics_panel(analytics: CompanyAnalyticsRecord | None) -> None:
    """Display backend-computed financial analytics without duplicating formulas."""
    render_section_header(
        label="FINANCIAL ANALYTICS",
        title="Returns, Moving Averages, Volatility & Volume Signals",
        description=(
            "Computed directly by the backend financial_analytics service over the "
            "company's full persisted series for the resolved data_source and data_type."
        ),
    )

    if analytics is None or analytics.observation_count == 0:
        render_empty_state(
            eyebrow="ANALYTICS UNAVAILABLE",
            title="No Single-Source Analytics Available",
            body=(
                "Analytics require persisted observations from a single resolved "
                "data_source. Specify a source or load historical data to view metrics."
            ),
            badge_text="Pending Data",
        )
        return

    pm: dict[str, Any] = analytics.price_metrics
    vm: dict[str, Any] = analytics.volatility_metrics
    volm: dict[str, Any] = analytics.volume_metrics
    pv: dict[str, Any] = analytics.price_volume_analysis

    daily_vol = vm.get("daily_volatility")
    ann_vol = vm.get("annualized_volatility")
    rel_vol = volm.get("relative_volume")
    corr = pv.get("pearson_correlation")
    classification = str(pv.get("classification") or "neutral").replace("_", " ").title()

    render_kpi_row(
        [
            {"label": "SMA 5", "value": _fmt_inr(pm.get("sma_5")), "meta": "5-session trailing close"},
            {"label": "SMA 10", "value": _fmt_inr(pm.get("sma_10")), "meta": "10-session trailing close"},
            {"label": "SMA 20", "value": _fmt_inr(pm.get("sma_20")), "meta": "20-session trailing close"},
            {
                "label": "Daily Volatility",
                "value": f"{daily_vol * 100:.2f}%" if daily_vol is not None else "—",
                "meta": f"{vm.get('return_count', 0)} returns",
            },
            {
                "label": "Annualized Vol",
                "value": f"{ann_vol * 100:.2f}%" if ann_vol is not None else "—",
                "meta": f"{vm.get('trading_days_assumption', 252)} trading days",
            },
        ]
    )

    render_kpi_row(
        [
            {
                "label": "Average Volume",
                "value": _fmt_vol(volm.get("average_volume")),
                "meta": f"{volm.get('valid_volume_count', 0)} valid sessions",
            },
            {
                "label": "Relative Volume",
                "value": f"{rel_vol:.2f}x" if rel_vol is not None else "—",
                "meta": "vs prior 20-day avg",
            },
            {
                "label": "Price-Volume Regime",
                "value": classification,
                "meta": f"Threshold ≥ {pv.get('elevated_volume_threshold', 1.2)}x",
            },
            {
                "label": "|Return|–Volume r",
                "value": f"{corr:+.3f}" if corr is not None else "—",
                "meta": f"{pv.get('paired_observation_count', 0)} paired sessions",
            },
        ]
    )

    note = pv.get("note")
    if note:
        st.caption(f"Methodology note: {note}")


def render_stock_explorer(ctx: FrontendContext) -> None:
    """Render the Stock Explorer research workspace connected to GET /api/market-data."""
    status_label = (
        "Historical OHLCV Ready · Non-Live Data"
        if ctx.backend_online
        else "Backend Offline · Market Data Unavailable"
    )
    status_variant = "online" if ctx.backend_online else "offline"

    render_page_header(
        eyebrow="EQUITY RESEARCH · HISTORICAL OHLCV ANALYTICS",
        title="Stock Explorer",
        subtitle=(
            "Inspect NSE issuer profiles, persisted daily historical OHLCV bars, and "
            "backend-computed financial analytics across tracked companies."
        ),
        status_label=status_label,
        status_variant=status_variant,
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
            index=3,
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

    render_company_dossier(selected_company, is_live_backend=ctx.backend_online)

    if selected_company.symbol == "TATAMOTORS":
        st.caption(
            "Ticker mapping note: Per NSE Circular NSE/CML/70875 (effective Oct 24, 2025), "
            "TATAMOTORS maps to TMPV.NS (Tata Motors Passenger Vehicles Limited). "
            "TMCV.NS (Commercial Vehicles) is a separately listed entity and is excluded."
        )

    invalid_range = start_date > end_date
    if invalid_range:
        st.warning("Start date cannot be after end date. Adjust the observation window.")

    observations: list[StockObservationRecord] = []
    analytics: CompanyAnalyticsRecord | None = None
    available_sources: list[str] = []
    api_error: str | None = None

    if ctx.backend_online and not invalid_range:
        with st.spinner(f"Loading historical OHLCV data for {selected_company.symbol}..."):
            res = ctx.client.list_market_data(
                symbol=selected_company.symbol,
                start_date=start_date.isoformat(),
                end_date=end_date.isoformat(),
                data_type="historical",
                include_analytics=True,
            )
        if not res.ok or res.data is None:
            api_error = res.error or "Failed to retrieve historical market data."
        else:
            observations = res.data.items
            analytics = res.data.analytics
            available_sources = res.data.available_sources

    render_section_header(
        label="SESSION METRICS",
        title="OHLCV Summary Strip",
        description=(
            "Latest available historical session within the selected date window. "
            "Historical daily bars are not live market quotes."
        ),
    )

    latest_bar = observations[-1] if observations else None
    if not ctx.backend_online:
        empty_meta = "Backend offline"
    elif invalid_range:
        empty_meta = "Invalid date range"
    elif api_error:
        empty_meta = "API error"
    else:
        empty_meta = "No observations"
    _render_ohlcv_kpis(latest_bar, analytics, empty_meta)

    if api_error:
        render_integrity_notice(
            title="Unable to Retrieve Historical Market Data",
            body=api_error,
            variant="warning",
        )
    elif ctx.backend_online and not invalid_range and observations:
        earliest = observations[0].recorded_at[:10]
        latest = observations[-1].recorded_at[:10]
        sources_text = ", ".join(available_sources) if available_sources else "—"
        tier_text = observations[-1].data_type
        st.caption(
            f"Coverage: **{len(observations)} observations** ({earliest} to {latest}) · "
            f"Source: `{sources_text}` · Tier: `{tier_text}` (not live market data)"
        )
    elif ctx.backend_online and not invalid_range and not observations:
        render_empty_state(
            eyebrow="NO OBSERVATIONS IN WINDOW",
            title=f"No Historical Data Found for {selected_company.symbol}",
            body=(
                f"No persisted historical OHLCV bars exist between {start_date.isoformat()} "
                f"and {end_date.isoformat()}. Expand the date window or import a CSV below."
            ),
            badge_text="0 Observations",
        )
    elif not ctx.backend_online:
        render_empty_state(
            eyebrow="BACKEND OFFLINE",
            title="Market Data Unavailable While Backend Is Offline",
            body=(
                "Start the FastAPI server to load persisted historical OHLCV observations "
                "and financial analytics for the selected NSE issuer."
            ),
            badge_text="GET /api/market-data Offline",
        )

    render_section_header(
        label="MARKET VISUALISATION",
        title="Price & Volume Charts",
        description=(
            "Interactive Plotly charts showing persisted closing prices (with latest "
            "backend SMA reference lines when available) and daily traded share volume."
        ),
    )

    if observations:
        dates = [obs.recorded_at[:10] for obs in observations]
        closes = [obs.close_price for obs in observations]
        volumes = [obs.volume for obs in observations]
        pm = analytics.price_metrics if analytics else {}
        price_fig = build_price_chart(
            symbol=selected_company.symbol,
            dates=dates,
            closes=closes,
            start_date=start_date.isoformat(),
            end_date=end_date.isoformat(),
            sma_5=pm.get("sma_5"),
            sma_10=pm.get("sma_10"),
            sma_20=pm.get("sma_20"),
        )
        volume_fig = build_volume_chart(
            symbol=selected_company.symbol,
            dates=dates,
            volumes=volumes,
            start_date=start_date.isoformat(),
            end_date=end_date.isoformat(),
        )
    else:
        price_fig = build_prepared_price_chart(
            symbol=selected_company.symbol,
            start_date=start_date.isoformat(),
            end_date=end_date.isoformat(),
        )
        volume_fig = build_prepared_volume_chart(
            symbol=selected_company.symbol,
            start_date=start_date.isoformat(),
            end_date=end_date.isoformat(),
        )

    st.plotly_chart(price_fig, width="stretch", config={"displayModeBar": True})
    st.plotly_chart(volume_fig, width="stretch", config={"displayModeBar": True})

    if ctx.backend_online and not invalid_range and not api_error:
        _render_analytics_panel(analytics)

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
                help="Origin label stored on every imported row (e.g. nse_bhavcopy, yahoo_finance_chart).",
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
