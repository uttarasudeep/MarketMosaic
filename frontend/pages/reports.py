"""Page 6 — Institutional Report Generation & Excel Exports."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from io import BytesIO
from typing import TYPE_CHECKING

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
import streamlit as st

from api.client import CompanyRecord
from components.cards import render_empty_state, render_info_card
from components.layout import (
    render_backend_status_banner,
    render_page_header,
    render_section_header,
)
from config import API_BASE_URL, COLORS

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


def render_reports(ctx: FrontendContext) -> None:
    """Render the Reports export workspace."""
    render_page_header(
        eyebrow="INSTITUTIONAL EXPORTS · OPENPYXL",
        title="Reports",
        subtitle=(
            "Export the live NSE issuer registry workbook and review analytical "
            "report readiness across market data, FinBERT sentiment, and risk analysis."
        ),
        status_label="Registry Export Active · Analytical Exports Pending",
        status_variant="pending",
    )

    render_backend_status_banner(
        backend_online=ctx.backend_online,
        error_message=ctx.backend_error,
        api_url=API_BASE_URL,
    )

    render_section_header(
        label="REPORT PARAMETERS",
        title="Configure Export Scope",
        description="Parameters applied to analytical workbook generation.",
    )

    today = date.today()
    company_options = ["All Tracked Companies"] + [
        f"{c.symbol} — {c.name}" for c in ctx.companies
    ]
    p_col1, p_col2, p_col3 = st.columns([1.8, 1.1, 1.1])
    with p_col1:
        selected_company = st.selectbox(
            "Company Scope",
            options=company_options,
            key="reports_company_scope",
        )
    with p_col2:
        start_date = st.date_input(
            "Period Start",
            value=today - timedelta(days=30),
            max_value=today,
            key="reports_start_date",
        )
    with p_col3:
        end_date = st.date_input(
            "Period End",
            value=today,
            max_value=today,
            key="reports_end_date",
        )

    st.caption(
        f"Selected window: {selected_company} · {start_date.isoformat()} to {end_date.isoformat()}"
    )

    render_section_header(
        label="ANALYTICAL WORKBOOKS",
        title="Scheduled Intelligence Report Suites",
        description=(
            "Downloads remain disabled until verified backend records exist—no fake "
            "or placeholder Excel statistics are produced."
        ),
    )

    sent_badge = "Workbook Export Not Yet Implemented"
    risk_badge = "Workbook Export Not Yet Implemented"
    if ctx.backend_online:
        sent_res = ctx.client.list_sentiment_results(limit=1, offset=0)
        if sent_res.ok and sent_res.data is not None:
            sent_badge = f"{sent_res.data.total} Sentiment Run(s) · Export Pending"
        risk_res = ctx.client.list_risk_assessments(limit=1, offset=0)
        if risk_res.ok and risk_res.data is not None:
            risk_badge = f"{risk_res.data.total} Risk Assessment(s) · Export Pending"

    report_specs = [
        (
            "Financial Analytics Reports",
            "OHLCV price bars, volume aggregates, daily return metrics, and explicit data_type provenance.",
            "Pending stock_data GET endpoint",
            "dl_financial_report",
        ),
        (
            "News Sentiment Reports",
            "FinBERT article-level probabilities, company sentiment summaries, and publisher attribution.",
            sent_badge,
            "dl_sentiment_report",
        ),
        (
            "Misinformation Risk Reports",
            "Explainable risk scores, contributing signal factors, and reviewer verification notes.",
            risk_badge,
            "dl_risk_report",
        ),
    ]

    cols = st.columns(3, gap="medium")
    for col, (title, desc, status_msg, btn_key) in zip(cols, report_specs):
        with col:
            render_info_card(
                title=title,
                body=desc,
                badge_text=status_msg,
                badge_variant="pending",
            )
            st.download_button(
                label="Download .xlsx (Unavailable)",
                data=b"",
                file_name="unavailable.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                disabled=True,
                key=btn_key,
                width="stretch",
                help="Disabled until verified backend records exist for this report category.",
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
        workbook_bytes = build_company_registry_workbook(ctx.companies)
        st.download_button(
            label=f"Download Tracked Company Registry ({len(ctx.companies)} NSE Issuers .xlsx)",
            data=workbook_bytes,
            file_name=f"marketmosaic_tracked_companies_{today.isoformat()}.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            key="dl_company_registry_xlsx",
        )
    else:
        render_empty_state(
            eyebrow="REGISTRY EXPORT UNAVAILABLE",
            title="Live Backend Required for Excel Export",
            body=(
                "Connect the FastAPI backend so MarketMosaic can export verified "
                "company registry records from SQLite without relying on offline "
                "fallback data."
            ),
            badge_text="Backend Offline",
        )
