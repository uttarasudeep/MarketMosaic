"""Page 6 — Institutional Report Generation & Excel Exports."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from io import BytesIO
from typing import TYPE_CHECKING

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
import streamlit as st

from api.client import CompanyRecord, MarketDataResponse, NewsArticleRecord, RiskRecord, SentimentRecord
from components.cards import render_empty_state, render_kpi_row
from components.layout import (
    render_backend_status_banner,
    render_integrity_notice,
    render_page_header,
    render_section_header,
)
from config import API_BASE_URL, COLORS
from pages.risk_analysis import fetch_all_risk_assessments
from pages.sentiment import fetch_all_news_articles, fetch_all_sentiment_results
from services.excel_reports import (
    REPORT_PERIOD_OPTIONS,
    REPORT_SHEET_MAP,
    REPORT_TYPES,
    REPORT_TYPE_COMBINED,
    build_report_dataset,
    generate_excel_report,
)

if TYPE_CHECKING:
    from app import FrontendContext


def build_company_registry_workbook(
    companies: list[CompanyRecord],
    generated_at: str | None = None,
) -> bytes:
    """Create a styled OpenPyXL workbook from verified backend company records."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Tracked NSE Companies"

    timestamp = generated_at or datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    burgundy_fill = PatternFill(
        start_color=COLORS["deep_burgundy"].lstrip("#"),
        end_color=COLORS["deep_burgundy"].lstrip("#"),
        fill_type="solid",
    )
    ivory_fill = PatternFill(
        start_color=COLORS["soft_ivory"].lstrip("#"),
        end_color=COLORS["soft_ivory"].lstrip("#"),
        fill_type="solid",
    )
    thin_stone = Side(border_style="thin", color=COLORS["stone"].lstrip("#"))
    cell_border = Border(left=thin_stone, right=thin_stone, top=thin_stone, bottom=thin_stone)

    ws["A1"] = "MARKETMOSAIC — TRACKED ISSUER REGISTRY"
    ws["A1"].font = Font(name="Georgia", size=14, bold=True, color=COLORS["deep_burgundy"].lstrip("#"))
    ws["A2"] = f"Source: GET /api/companies | Generated: {timestamp} | Scope: Tracked NSE issuer registry"
    ws["A2"].font = Font(name="Calibri", size=10, italic=True, color=COLORS["muted_taupe"].lstrip("#"))

    headers = ["ID", "Company Name", "Symbol", "Exchange", "Sector", "Created At"]
    header_row = 4
    for col_idx, heading in enumerate(headers, start=1):
        cell = ws.cell(row=header_row, column=col_idx, value=heading)
        cell.fill = burgundy_fill
        cell.font = Font(name="Calibri", size=10, bold=True, color="FBF9F5")
        cell.alignment = Alignment(horizontal="left", vertical="center")
        cell.border = cell_border

    for offset, company in enumerate(companies, start=1):
        row_idx = header_row + offset
        values = [
            company.id,
            company.name,
            company.symbol,
            company.exchange,
            company.sector or "Unclassified",
            company.created_at or "—",
        ]
        for col_idx, val in enumerate(values, start=1):
            cell = ws.cell(row=row_idx, column=col_idx, value=val)
            cell.fill = ivory_fill
            cell.font = Font(name="Calibri", size=10, color=COLORS["espresso"].lstrip("#"))
            cell.border = cell_border
            cell.alignment = Alignment(horizontal="left", vertical="center")

    col_widths = [8, 34, 16, 12, 32, 24]
    for idx, width in enumerate(col_widths, start=1):
        col_letter = ws.cell(row=header_row, column=idx).column_letter
        ws.column_dimensions[col_letter].width = width

    buffer = BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


def _report_filename(symbol: str, report_type: str, period_days: int, end_date: date) -> str:
    slug = report_type.lower().replace(" ", "_")
    return f"marketmosaic_{symbol.lower()}_{slug}_{period_days}d_{end_date.isoformat()}.xlsx"


def render_reports(ctx: FrontendContext) -> None:
    """Render the Reports export workspace."""
    status_label = (
        "Analytical Excel Exports Ready"
        if ctx.backend_online
        else "Backend Offline · Exports Unavailable"
    )
    status_variant = "online" if ctx.backend_online else "offline"

    render_page_header(
        eyebrow="INSTITUTIONAL EXPORTS · OPENPYXL",
        title="Reports",
        subtitle=(
            "Generate downloadable Excel workbooks from persisted SQLite records across "
            "financial analytics, FinBERT sentiment, misinformation risk, and combined "
            "company intelligence — without rerunning any inference."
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
            eyebrow="COMPANY REGISTRY EMPTY",
            title="No Tracked Companies Available for Reporting",
            body="Connect the FastAPI backend with seeded companies to generate Excel reports.",
            badge_text="0 Companies",
        )
        return

    render_section_header(
        label="REPORT PARAMETERS",
        title="Configure Analytical Excel Report",
        description=(
            "Select a tracked company, lookback period (5, 10, or 20 days), and report "
            "suite. Combined Company Intelligence is selected by default."
        ),
    )

    today = date.today()
    company_map = {f"{c.symbol} — {c.name}": c for c in ctx.companies}
    p_col1, p_col2, p_col3 = st.columns([1.8, 1.0, 1.8], vertical_alignment="bottom")
    with p_col1:
        selected_company_label = st.selectbox(
            "Company",
            options=list(company_map.keys()),
            key="reports_company_select",
        )
        selected_company = company_map[selected_company_label]
    with p_col2:
        period_days = st.selectbox(
            "Reporting Period",
            options=list(REPORT_PERIOD_OPTIONS),
            index=2,  # Default: 20 days
            format_func=lambda d: f"Last {d} days",
            key="reports_period_days",
        )
    with p_col3:
        report_type = st.selectbox(
            "Report Type",
            options=list(REPORT_TYPES),
            index=0,  # Default: Combined Company Intelligence
            key="reports_report_type",
        )

    start_date = today - timedelta(days=period_days)
    end_date = today
    included_sheets = REPORT_SHEET_MAP[report_type]
    st.caption(
        f"Scope: **{selected_company.symbol}** · Window: {start_date.isoformat()} to "
        f"{end_date.isoformat()} ({period_days} days) · Sheets ({len(included_sheets)}): "
        f"{', '.join(included_sheets)}"
    )

    render_section_header(
        label="ANALYTICAL WORKBOOK EXPORT",
        title=f"{report_type} (.xlsx)",
        description=(
            "Reads persisted records via GET endpoints only. Never executes FinBERT "
            "inference or risk assessments during report generation."
        ),
    )

    if not ctx.backend_online:
        render_empty_state(
            eyebrow="BACKEND OFFLINE",
            title="Live Backend Required for Analytical Excel Export",
            body=(
                "Start the FastAPI server so MarketMosaic can compile persisted news, "
                "sentiment, risk, and historical OHLCV records into an Excel workbook."
            ),
            badge_text="Offline Mode",
        )
    else:
        api_notes: list[str] = []
        news_articles: list[NewsArticleRecord] = []
        sentiment_records: list[SentimentRecord] = []
        risk_records: list[RiskRecord] = []
        market_data: MarketDataResponse | None = None

        need_news = report_type != "Financial Analytics"
        need_sentiment = report_type in (REPORT_TYPE_COMBINED, "Sentiment Analysis")
        need_risk = report_type in (REPORT_TYPE_COMBINED, "Misinformation Risk")
        need_market = report_type in (REPORT_TYPE_COMBINED, "Financial Analytics")

        with st.spinner(f"Compiling persisted data for {selected_company.symbol}..."):
            if need_news:
                news_articles, news_err = fetch_all_news_articles(
                    ctx.client, symbol=selected_company.symbol
                )
                if news_err:
                    api_notes.append(f"News API error: {news_err}")

            if need_sentiment:
                sentiment_records, sent_err = fetch_all_sentiment_results(
                    ctx.client, symbol=selected_company.symbol
                )
                if sent_err:
                    api_notes.append(f"Sentiment API error: {sent_err}")

            if need_risk:
                risk_records, risk_err = fetch_all_risk_assessments(
                    ctx.client, symbol=selected_company.symbol
                )
                if risk_err:
                    api_notes.append(f"Risk API error: {risk_err}")

            if need_market:
                md_res = ctx.client.list_market_data(
                    symbol=selected_company.symbol,
                    start_date=start_date.isoformat(),
                    end_date=end_date.isoformat(),
                    data_type="historical",
                    include_analytics=True,
                )
                if md_res.ok and md_res.data is not None:
                    market_data = md_res.data
                else:
                    api_notes.append(
                        f"Market Data API error: {md_res.error or 'unavailable'}"
                    )

        dataset = build_report_dataset(
            company=selected_company,
            period_days=period_days,
            start_date=start_date,
            end_date=end_date,
            news_articles=news_articles,
            sentiment_records=sentiment_records,
            risk_records=risk_records,
            market_data=market_data,
            api_notes=api_notes,
        )

        render_kpi_row(
            [
                {
                    "label": "News in Window",
                    "value": str(dataset.total_articles),
                    "meta": f"{dataset.excluded_missing_published_at} missing date",
                    "pending": not need_news,
                },
                {
                    "label": "Sentiment Covered",
                    "value": f"{dataset.distinct_sentiment_covered}/{dataset.total_articles}" if need_news else "—",
                    "meta": "Distinct article IDs",
                    "pending": not need_sentiment,
                },
                {
                    "label": "Risk Covered",
                    "value": f"{dataset.distinct_risk_covered}/{dataset.total_articles}" if need_news else "—",
                    "meta": "Distinct article IDs",
                    "pending": not need_risk,
                },
                {
                    "label": "OHLCV Bars",
                    "value": str(len(dataset.market_bars)) if need_market else "—",
                    "meta": dataset.market_source or "No source resolved",
                    "pending": not need_market,
                },
            ]
        )

        if api_notes:
            render_integrity_notice(
                title="Partial Data Notice",
                body=" · ".join(api_notes),
                variant="warning",
            )

        workbook_bytes = generate_excel_report(dataset, report_type=report_type)
        filename = _report_filename(
            selected_company.symbol, report_type, period_days, end_date
        )
        st.download_button(
            label=f"Download {report_type} Report (.xlsx)",
            data=workbook_bytes,
            file_name=filename,
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            type="primary",
            key="dl_analytical_report_xlsx",
        )

        render_integrity_notice(
            title="Analytical Integrity Notice",
            body=(
                "Workbooks contain persisted records only. FinBERT sentiment measures "
                "tone (not truthfulness), risk scores are explainable indicators (not "
                "definitive classifications), and historical Yahoo Finance chart data "
                "is not guaranteed live data."
            ),
        )

    render_section_header(
        label="VERIFIED BACKEND EXPORT",
        title="Tracked Issuer Registry (.xlsx)",
        description=(
            "Export live company records returned by GET /api/companies using "
            "OpenPyXL institutional workbook formatting."
        ),
    )

    if ctx.backend_online and ctx.companies:
        registry_bytes = build_company_registry_workbook(ctx.companies)
        st.download_button(
            label=f"Download Tracked Company Registry ({len(ctx.companies)} NSE Issuers .xlsx)",
            data=registry_bytes,
            file_name=f"marketmosaic_tracked_companies_{today.isoformat()}.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            key="dl_company_registry_xlsx",
        )
    else:
        render_empty_state(
            eyebrow="REGISTRY EXPORT UNAVAILABLE",
            title="Live Backend Required for Registry Export",
            body=(
                "Connect the FastAPI backend so MarketMosaic can export verified "
                "company registry records from SQLite without relying on offline "
                "fallback data."
            ),
            badge_text="Backend Offline",
        )
