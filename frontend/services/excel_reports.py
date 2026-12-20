"""OpenPyXL analytical Excel reporting engine for MarketMosaic.

Generates downloadable institutional `.xlsx` workbooks strictly from persisted
backend records returned via read-only GET endpoints. Never invokes FinBERT
sentiment inference or misinformation-risk assessment.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from io import BytesIO
from typing import Any
import unicodedata
from urllib.parse import urlparse

from openpyxl import Workbook
from openpyxl.formatting.rule import CellIsRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from api.client import (
    CompanyAnalyticsRecord,
    CompanyRecord,
    MarketDataResponse,
    NewsArticleRecord,
    RiskRecord,
    SentimentRecord,
    StockObservationRecord,
)
from config import COLORS

REPORT_TYPE_COMBINED = "Combined Company Intelligence"
REPORT_TYPE_FINANCIAL = "Financial Analytics"
REPORT_TYPE_SENTIMENT = "Sentiment Analysis"
REPORT_TYPE_RISK = "Misinformation Risk"

REPORT_TYPES: tuple[str, ...] = (
    REPORT_TYPE_COMBINED,
    REPORT_TYPE_FINANCIAL,
    REPORT_TYPE_SENTIMENT,
    REPORT_TYPE_RISK,
)
REPORT_PERIOD_OPTIONS: tuple[int, ...] = (5, 10, 20)

SHEET_EXECUTIVE_SUMMARY = "Executive Summary"
SHEET_NEWS_ARTICLES = "News Articles"
SHEET_SENTIMENT = "Sentiment Analysis"
SHEET_RISK = "Risk Assessment"
SHEET_MARKET = "Market Performance"
SHEET_METHODOLOGY = "Methodology and Data Coverage"

REPORT_SHEET_MAP: dict[str, tuple[str, ...]] = {
    REPORT_TYPE_FINANCIAL: (
        SHEET_EXECUTIVE_SUMMARY,
        SHEET_MARKET,
        SHEET_METHODOLOGY,
    ),
    REPORT_TYPE_SENTIMENT: (
        SHEET_EXECUTIVE_SUMMARY,
        SHEET_NEWS_ARTICLES,
        SHEET_SENTIMENT,
        SHEET_METHODOLOGY,
    ),
    REPORT_TYPE_RISK: (
        SHEET_EXECUTIVE_SUMMARY,
        SHEET_NEWS_ARTICLES,
        SHEET_RISK,
        SHEET_METHODOLOGY,
    ),
    REPORT_TYPE_COMBINED: (
        SHEET_EXECUTIVE_SUMMARY,
        SHEET_NEWS_ARTICLES,
        SHEET_SENTIMENT,
        SHEET_RISK,
        SHEET_MARKET,
        SHEET_METHODOLOGY,
    ),
}

INTERPRETATION_WARNINGS: tuple[str, ...] = (
    "FinBERT sentiment scores measure financial tone only and do not establish whether an article is truthful.",
    "Risk scores are explainable indicators based on available signals, not definitive misinformation classifications.",
    "Sentiment-price divergence does not prove misinformation.",
    "Yahoo Finance chart data is historical daily OHLCV data, not guaranteed live market data.",
    "TATAMOTORS represents the post-demerger TMPV listing (TMPV.NS, NSE Circular NSE/CML/70875, effective Oct 24, 2025) in the current dataset; TMCV.NS is excluded.",
)

# Palette helpers (strip '#')
_BURGUNDY = COLORS["deep_burgundy"].lstrip("#")
_ESPRESSO = COLORS["espresso"].lstrip("#")
_SAND = COLORS["warm_sand"].lstrip("#")
_IVORY = COLORS["soft_ivory"].lstrip("#")
_STONE = COLORS["stone"].lstrip("#")
_TAUPE = COLORS["muted_taupe"].lstrip("#")
_GOLD = COLORS["antique_gold"].lstrip("#")

_HEADER_FILL = PatternFill(start_color=_BURGUNDY, end_color=_BURGUNDY, fill_type="solid")
_SECTION_FILL = PatternFill(start_color=_SAND, end_color=_SAND, fill_type="solid")
_ROW_FILL = PatternFill(start_color=_IVORY, end_color=_IVORY, fill_type="solid")
_ALT_ROW_FILL = PatternFill(start_color="F5F1EA", end_color="F5F1EA", fill_type="solid")
_THIN_SIDE = Side(border_style="thin", color=_STONE)
_BORDER = Border(left=_THIN_SIDE, right=_THIN_SIDE, top=_THIN_SIDE, bottom=_THIN_SIDE)

_TITLE_FONT = Font(name="Georgia", size=15, bold=True, color=_BURGUNDY)
_SUBTITLE_FONT = Font(name="Calibri", size=10, italic=True, color=_TAUPE)
_SECTION_FONT = Font(name="Calibri", size=11, bold=True, color=_BURGUNDY)
_HEADER_FONT = Font(name="Calibri", size=10, bold=True, color="FBF9F5")
_BODY_FONT = Font(name="Calibri", size=10, color=_ESPRESSO)
_BOLD_FONT = Font(name="Calibri", size=10, bold=True, color=_ESPRESSO)
_LINK_FONT = Font(name="Calibri", size=10, color=_BURGUNDY, underline="single")
_WARN_FONT = Font(name="Calibri", size=9.5, italic=True, color=_ESPRESSO)

# Conditional formatting fills
_POS_FILL = PatternFill(start_color="E2F0E6", end_color="E2F0E6", fill_type="solid")
_NEU_FILL = PatternFill(start_color="FBF3DD", end_color="FBF3DD", fill_type="solid")
_NEG_FILL = PatternFill(start_color="F8E2E2", end_color="F8E2E2", fill_type="solid")
_HIGH_FILL = PatternFill(start_color="F7E3D7", end_color="F7E3D7", fill_type="solid")
_GRAY_FILL = PatternFill(start_color="EAE6DF", end_color="EAE6DF", fill_type="solid")


@dataclass(frozen=True)
class ReportDataset:
    """Validated, deduplicated, persisted-only snapshot used to build Excel workbooks."""

    company: CompanyRecord
    period_days: int
    start_date: date
    end_date: date
    generated_at: str
    articles: list[NewsArticleRecord]
    excluded_missing_published_at: int
    excluded_outside_window: int
    latest_sentiment: dict[int, SentimentRecord]
    latest_risk: dict[int, RiskRecord]
    total_sentiment_runs_seen: int
    total_risk_runs_seen: int
    market_bars: list[StockObservationRecord]
    market_source: str | None
    market_data_type: str | None
    available_market_sources: list[str]
    market_analytics: CompanyAnalyticsRecord | None
    multi_source_warning: bool = False
    api_notes: list[str] = field(default_factory=list)

    @property
    def total_articles(self) -> int:
        return len(self.articles)

    @property
    def distinct_sentiment_covered(self) -> int:
        return sum(1 for a in self.articles if a.id in self.latest_sentiment)

    @property
    def distinct_risk_covered(self) -> int:
        return sum(1 for a in self.articles if a.id in self.latest_risk)

    @property
    def sentiment_distribution(self) -> dict[str, int]:
        counts: Counter[str] = Counter()
        for a in self.articles:
            rec = self.latest_sentiment.get(a.id)
            if rec is None:
                counts["Not analysed"] += 1
            else:
                counts[rec.predicted_sentiment.strip().lower()] += 1
        return {
            "positive": counts["positive"],
            "neutral": counts["neutral"],
            "negative": counts["negative"],
            "Not analysed": counts["Not analysed"],
        }

    @property
    def risk_distribution(self) -> dict[str, int]:
        counts: Counter[str] = Counter()
        for a in self.articles:
            rec = self.latest_risk.get(a.id)
            if rec is None:
                counts["Not assessed"] += 1
            else:
                counts[rec.risk_level] += 1
        return {
            "Low": counts["Low"],
            "Moderate": counts["Moderate"],
            "High": counts["High"],
            "Critical": counts["Critical"],
            "Insufficient Data": counts["Insufficient Data"],
            "Not assessed": counts["Not assessed"],
        }


def _parse_iso_date_prefix(raw_ts: str | None) -> date | None:
    if not raw_ts or len(raw_ts.strip()) < 10:
        return None
    try:
        return date.fromisoformat(raw_ts.strip()[:10])
    except ValueError:
        return None


def filter_news_by_published_window(
    articles: list[NewsArticleRecord],
    start_date: date,
    end_date: date,
) -> tuple[list[NewsArticleRecord], int, int]:
    """Deduplicate by article ID and filter strictly by `published_at` calendar date."""
    unique_by_id: dict[int, NewsArticleRecord] = {}
    for article in articles:
        if article.id not in unique_by_id:
            unique_by_id[article.id] = article

    in_window: list[NewsArticleRecord] = []
    missing_date = 0
    outside_window = 0

    for article in unique_by_id.values():
        pub_date = _parse_iso_date_prefix(article.published_at)
        if pub_date is None:
            missing_date += 1
            continue
        if start_date <= pub_date <= end_date:
            in_window.append(article)
        else:
            outside_window += 1

    in_window.sort(key=lambda a: (a.published_at or "", a.id), reverse=True)
    return in_window, missing_date, outside_window


def latest_sentiment_by_article(
    records: list[SentimentRecord],
) -> dict[int, SentimentRecord]:
    """Return newest sentiment record per article_id using (analysed_at, id)."""
    latest: dict[int, SentimentRecord] = {}
    for rec in records:
        prev = latest.get(rec.article_id)
        if prev is None or (rec.analysed_at, rec.id) > (prev.analysed_at, prev.id):
            latest[rec.article_id] = rec
    return latest


def latest_risk_by_article(records: list[RiskRecord]) -> dict[int, RiskRecord]:
    """Return newest risk assessment per article_id using (assessed_at, id)."""
    latest: dict[int, RiskRecord] = {}
    for rec in records:
        prev = latest.get(rec.article_id)
        if prev is None or (rec.assessed_at, rec.id) > (prev.assessed_at, prev.id):
            latest[rec.article_id] = rec
    return latest


def build_report_dataset(
    *,
    company: CompanyRecord,
    period_days: int,
    start_date: date,
    end_date: date,
    news_articles: list[NewsArticleRecord],
    sentiment_records: list[SentimentRecord],
    risk_records: list[RiskRecord],
    market_data: MarketDataResponse | None,
    generated_at: str | None = None,
    api_notes: list[str] | None = None,
) -> ReportDataset:
    """Assemble a clean, source-isolated snapshot for Excel report generation."""
    ts = generated_at or datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

    company_news = [
        a
        for a in news_articles
        if (a.company_symbol or "").upper() == company.symbol.upper()
    ]
    in_window_news, missing_pub, outside_window = filter_news_by_published_window(
        company_news, start_date, end_date
    )

    window_ids = {a.id for a in in_window_news}
    company_sentiment = [r for r in sentiment_records if r.article_id in window_ids]
    company_risk = [r for r in risk_records if r.article_id in window_ids]

    latest_sent = latest_sentiment_by_article(company_sentiment)
    latest_risk = latest_risk_by_article(company_risk)

    market_bars: list[StockObservationRecord] = []
    available_sources: list[str] = []
    resolved_source: str | None = None
    resolved_type: str | None = None
    analytics: CompanyAnalyticsRecord | None = None
    multi_source_warning = False
    notes = list(api_notes or [])

    if market_data is not None:
        available_sources = list(market_data.available_sources)
        if len(available_sources) > 1 and not market_data.data_source:
            multi_source_warning = True
            notes.append(
                f"Multiple market-data sources found ({', '.join(available_sources)}); "
                "analytics are withheld to avoid silently mixing providers."
            )
            market_bars = []
            analytics = None
        else:
            distinct_types = {bar.data_type for bar in market_data.items}
            if len(distinct_types) > 1 and not market_data.data_type:
                multi_source_warning = True
                notes.append(
                    f"Multiple market-data types found ({', '.join(sorted(distinct_types))}); "
                    "observations are withheld to avoid mixing tiers."
                )
                market_bars = []
                analytics = None
            else:
                market_bars = list(market_data.items)
                resolved_source = (
                    market_data.data_source
                    or (available_sources[0] if len(available_sources) == 1 else None)
                )
                resolved_type = market_data.data_type or (
                    next(iter(distinct_types)) if len(distinct_types) == 1 else None
                )
                analytics = market_data.analytics

    return ReportDataset(
        company=company,
        period_days=period_days,
        start_date=start_date,
        end_date=end_date,
        generated_at=ts,
        articles=in_window_news,
        excluded_missing_published_at=missing_pub,
        excluded_outside_window=outside_window,
        latest_sentiment=latest_sent,
        latest_risk=latest_risk,
        total_sentiment_runs_seen=len(company_sentiment),
        total_risk_runs_seen=len(company_risk),
        market_bars=market_bars,
        market_source=resolved_source,
        market_data_type=resolved_type,
        available_market_sources=available_sources,
        market_analytics=analytics,
        multi_source_warning=multi_source_warning,
        api_notes=notes,
    )


_FORMULA_TRIGGERS: tuple[str, ...] = ("=", "+", "-", "@")
_FORMULA_PREFIXES: tuple[str, ...] = ("=", "+", "-", "@", "\t", "\r")


def _neutralize_formula_text(value: str) -> str:
    """Prefix formula-triggering leading characters so spreadsheet apps treat text literally."""
    if value.startswith(_FORMULA_PREFIXES):
        return f"'{value}"
    idx = 0
    length = len(value)
    while idx < length and (
        value[idx].isspace() or unicodedata.category(value[idx]) == "Cc"
    ):
        idx += 1
    if idx < length and value[idx] in _FORMULA_TRIGGERS:
        return f"'{value}"
    return value


def _set_cell_value(cell: Any, value: Any) -> None:
    """Assign cell values safely, forcing untrusted strings to explicit string type ('s')."""
    if isinstance(value, str):
        cell.value = _neutralize_formula_text(value)
        cell.data_type = "s"
    else:
        cell.value = value


def _is_safe_http_url(url: str | None) -> bool:
    """Allow clickable Excel hyperlinks only for http:// and https:// URLs."""
    if not url or not isinstance(url, str):
        return False
    parsed = urlparse(url.strip())
    return parsed.scheme.lower() in {"http", "https"} and bool(parsed.netloc)


def _apply_banner(ws: Worksheet, title: str, subtitle: str, col_span: int) -> None:
    title_cell = ws.cell(row=1, column=1)
    _set_cell_value(title_cell, title)
    title_cell.font = _TITLE_FONT
    subtitle_cell = ws.cell(row=2, column=1)
    _set_cell_value(subtitle_cell, subtitle)
    subtitle_cell.font = _SUBTITLE_FONT
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=col_span)
    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=col_span)
    ws.row_dimensions[1].height = 24
    ws.row_dimensions[2].height = 18


def _style_table_header(ws: Worksheet, row_idx: int, headers: list[str]) -> None:
    for col_idx, heading in enumerate(headers, start=1):
        cell = ws.cell(row=row_idx, column=col_idx)
        _set_cell_value(cell, heading)
        cell.fill = _HEADER_FILL
        cell.font = _HEADER_FONT
        cell.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
        cell.border = _BORDER
    ws.row_dimensions[row_idx].height = 24


def _set_col_widths(ws: Worksheet, widths: list[int]) -> None:
    for idx, width in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(idx)].width = width


def _write_kv_section(
    ws: Worksheet,
    start_row: int,
    section_title: str,
    pairs: list[tuple[str, Any, str | None]],
) -> int:
    hdr = ws.cell(row=start_row, column=1)
    _set_cell_value(hdr, section_title)
    hdr.font = _SECTION_FONT
    hdr.fill = _SECTION_FILL
    hdr.border = _BORDER
    ws.cell(row=start_row, column=2, value="").fill = _SECTION_FILL
    ws.cell(row=start_row, column=2).border = _BORDER
    ws.merge_cells(start_row=start_row, start_column=1, end_row=start_row, end_column=2)

    row = start_row + 1
    for label, value, num_fmt in pairs:
        c_key = ws.cell(row=row, column=1)
        c_val = ws.cell(row=row, column=2)
        _set_cell_value(c_key, label)
        _set_cell_value(c_val, value)
        c_key.font = _BOLD_FONT
        c_val.font = _BODY_FONT
        c_key.fill = _ROW_FILL
        c_val.fill = _ROW_FILL
        c_key.border = _BORDER
        c_val.border = _BORDER
        c_key.alignment = Alignment(horizontal="left", vertical="center")
        c_val.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
        if num_fmt and isinstance(value, (int, float)):
            c_val.number_format = num_fmt
        row += 1
    return row + 1


def _build_executive_summary_sheet(
    ws: Worksheet, ds: ReportDataset, report_type: str
) -> None:
    _apply_banner(
        ws,
        f"MARKETMOSAIC — {report_type.upper()}",
        f"{ds.company.symbol} ({ds.company.name}) · {ds.start_date.isoformat()} to {ds.end_date.isoformat()} · Generated {ds.generated_at}",
        col_span=4,
    )
    ws.views.sheetView[0].showGridLines = False

    sent_cov = (
        ds.distinct_sentiment_covered / ds.total_articles
        if ds.total_articles > 0
        else None
    )
    risk_cov = (
        ds.distinct_risk_covered / ds.total_articles if ds.total_articles > 0 else None
    )

    row = 4
    row = _write_kv_section(
        ws,
        row,
        "REPORT SCOPE & COVERAGE",
        [
            ("Company", f"{ds.company.name} ({ds.company.symbol})", None),
            ("Exchange / Sector", f"{ds.company.exchange} · {ds.company.sector or 'Unclassified'}", None),
            ("Reporting Period", f"Last {ds.period_days} days ({ds.start_date.isoformat()} to {ds.end_date.isoformat()})", None),
            ("Generated At", ds.generated_at, None),
            ("News Articles in Window", ds.total_articles, "#,##0"),
            ("Distinct Articles with Sentiment", ds.distinct_sentiment_covered, "#,##0"),
            ("Sentiment Coverage", sent_cov if sent_cov is not None else "Not applicable (0 articles)", "0.00%"),
            ("Distinct Articles with Risk Assessment", ds.distinct_risk_covered, "#,##0"),
            ("Risk Coverage", risk_cov if risk_cov is not None else "Not applicable (0 articles)", "0.00%"),
            ("Market OHLCV Observations in Window", len(ds.market_bars), "#,##0"),
            ("Market Data Source / Tier", f"{ds.market_source or 'Unavailable'} / {ds.market_data_type or 'Unavailable'}", None),
        ],
    )

    pm = ds.market_analytics.price_metrics if ds.market_analytics else {}
    vm = ds.market_analytics.volatility_metrics if ds.market_analytics else {}
    volm = ds.market_analytics.volume_metrics if ds.market_analytics else {}
    pv = ds.market_analytics.price_volume_analysis if ds.market_analytics else {}

    row = _write_kv_section(
        ws,
        row,
        "KEY FINANCIAL METRICS (BACKEND FULL-SERIES ANALYTICS)",
        [
            ("Latest Close Price", pm.get("latest_close_price") if pm.get("latest_close_price") is not None else "Not available", "₹#,##0.00"),
            ("Daily Price Change", pm.get("daily_price_change") if pm.get("daily_price_change") is not None else "Not available", "₹#,##0.00"),
            ("Daily Return (%)", (pm.get("daily_return_pct") / 100.0) if pm.get("daily_return_pct") is not None else "Not available", "0.00%"),
            ("SMA 5 / SMA 10 / SMA 20", f"{pm.get('sma_5') if pm.get('sma_5') is not None else '—'} / {pm.get('sma_10') if pm.get('sma_10') is not None else '—'} / {pm.get('sma_20') if pm.get('sma_20') is not None else '—'}", None),
            ("Annualized Volatility", vm.get("annualized_volatility") if vm.get("annualized_volatility") is not None else "Not available", "0.00%"),
            ("Latest Volume", volm.get("latest_volume") if volm.get("latest_volume") is not None else "Not available", "#,##0"),
            ("Relative Volume (vs prior 20d)", volm.get("relative_volume") if volm.get("relative_volume") is not None else "Not available", "0.00\"x\""),
            ("Price-Volume Regime", str(pv.get("classification") or "Not available").replace("_", " ").title(), None),
        ],
    )

    sent_dist = ds.sentiment_distribution
    row = _write_kv_section(
        ws,
        row,
        "SENTIMENT DISTRIBUTION (LATEST PER DISTINCT ARTICLE)",
        [(label.title(), count, "#,##0") for label, count in sent_dist.items()],
    )

    risk_dist = ds.risk_distribution
    row = _write_kv_section(
        ws,
        row,
        "RISK DISTRIBUTION (LATEST PER DISTINCT ARTICLE)",
        [(label, count, "#,##0") for label, count in risk_dist.items()],
    )

    warn_hdr = ws.cell(row=row, column=1, value="IMPORTANT LIMITATIONS & INTERPRETATION WARNINGS")
    warn_hdr.font = _SECTION_FONT
    warn_hdr.fill = _SECTION_FILL
    warn_hdr.border = _BORDER
    ws.cell(row=row, column=2, value="").fill = _SECTION_FILL
    ws.cell(row=row, column=2).border = _BORDER
    ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=2)
    row += 1
    for warning in INTERPRETATION_WARNINGS:
        c = ws.cell(row=row, column=1, value=f"• {warning}")
        c.font = _WARN_FONT
        c.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=2)
        ws.row_dimensions[row].height = 24
        row += 1

    _set_col_widths(ws, [38, 48, 16, 16])


def _build_news_sheet(ws: Worksheet, ds: ReportDataset) -> None:
    headers = [
        "Article ID",
        "Company",
        "Headline",
        "Publisher",
        "Published At",
        "URL",
    ]
    _apply_banner(
        ws,
        f"NEWS ARTICLES — {ds.company.symbol}",
        f"Filtered strictly by publication timestamp ({ds.start_date.isoformat()} to {ds.end_date.isoformat()}) · Deduplicated by article ID",
        col_span=len(headers),
    )
    header_row = 4
    _style_table_header(ws, header_row, headers)

    for idx, article in enumerate(ds.articles, start=1):
        r = header_row + idx
        fill = _ROW_FILL if idx % 2 == 1 else _ALT_ROW_FILL
        values = [
            article.id,
            article.company_symbol or ds.company.symbol,
            article.headline,
            article.publisher or "Unknown",
            article.published_at or "Missing",
            article.article_url,
        ]
        for col_idx, val in enumerate(values, start=1):
            cell = ws.cell(row=r, column=col_idx)
            _set_cell_value(cell, val)
            cell.fill = fill
            cell.border = _BORDER
            cell.alignment = Alignment(horizontal="left", vertical="center", wrap_text=(col_idx == 3))
            if col_idx == 6 and _is_safe_http_url(article.article_url):
                cell.hyperlink = article.article_url.strip()
                cell.font = _LINK_FONT
            else:
                cell.font = _BODY_FONT

    last_row = max(header_row, header_row + len(ds.articles))
    ws.freeze_panes = f"A{header_row + 1}"
    ws.auto_filter.ref = f"A{header_row}:{get_column_letter(len(headers))}{last_row}"
    _set_col_widths(ws, [12, 14, 58, 22, 24, 48])


def _build_sentiment_sheet(ws: Worksheet, ds: ReportDataset) -> None:
    headers = [
        "Article ID",
        "Headline",
        "Model Name",
        "Positive Score",
        "Neutral Score",
        "Negative Score",
        "Predicted Sentiment",
        "Analysis Timestamp",
    ]
    _apply_banner(
        ws,
        f"SENTIMENT ANALYSIS — {ds.company.symbol}",
        "Latest persisted FinBERT result per article · Missing analyses are left blank (never zero)",
        col_span=len(headers),
    )
    header_row = 4
    _style_table_header(ws, header_row, headers)

    for idx, article in enumerate(ds.articles, start=1):
        r = header_row + idx
        fill = _ROW_FILL if idx % 2 == 1 else _ALT_ROW_FILL
        rec = ds.latest_sentiment.get(article.id)
        if rec is None:
            values: list[Any] = [
                article.id,
                article.headline,
                "Not analysed",
                None,
                None,
                None,
                "Not analysed",
                None,
            ]
        else:
            values = [
                article.id,
                article.headline,
                rec.model_name,
                rec.positive_score,
                rec.neutral_score,
                rec.negative_score,
                rec.predicted_sentiment.lower(),
                rec.analysed_at,
            ]
        for col_idx, val in enumerate(values, start=1):
            cell = ws.cell(row=r, column=col_idx)
            _set_cell_value(cell, val)
            cell.fill = fill
            cell.font = _BODY_FONT
            cell.border = _BORDER
            cell.alignment = Alignment(horizontal="left", vertical="center", wrap_text=(col_idx == 2))
            if col_idx in (4, 5, 6) and isinstance(val, (int, float)):
                cell.number_format = "0.0000"

    last_row = max(header_row, header_row + len(ds.articles))
    if ds.articles:
        rng = f"G{header_row + 1}:G{last_row}"
        ws.conditional_formatting.add(
            rng, CellIsRule(operator="equal", formula=['"positive"'], fill=_POS_FILL)
        )
        ws.conditional_formatting.add(
            rng, CellIsRule(operator="equal", formula=['"neutral"'], fill=_NEU_FILL)
        )
        ws.conditional_formatting.add(
            rng, CellIsRule(operator="equal", formula=['"negative"'], fill=_NEG_FILL)
        )

    ws.freeze_panes = f"A{header_row + 1}"
    ws.auto_filter.ref = f"A{header_row}:{get_column_letter(len(headers))}{last_row}"
    _set_col_widths(ws, [12, 52, 20, 15, 14, 15, 20, 24])


def _format_risk_factors_text(rec: RiskRecord) -> str:
    if not rec.risk_factors:
        return "None recorded"
    parts: list[str] = []
    for f in rec.risk_factors:
        score_str = f"{f.score:.1f}" if f.score is not None else "N/A"
        parts.append(f"{f.label} ({f.status}, score={score_str})")
    return "; ".join(parts)


def _build_risk_sheet(ws: Worksheet, ds: ReportDataset) -> None:
    headers = [
        "Article ID",
        "Headline",
        "Risk Score",
        "Risk Level",
        "Risk Factors",
        "Explanation",
        "Assessment Timestamp",
    ]
    _apply_banner(
        ws,
        f"MISINFORMATION RISK ASSESSMENT — {ds.company.symbol}",
        "Latest persisted explainable risk assessment per article · Missing assessments are left blank (never zero)",
        col_span=len(headers),
    )
    header_row = 4
    _style_table_header(ws, header_row, headers)

    for idx, article in enumerate(ds.articles, start=1):
        r = header_row + idx
        fill = _ROW_FILL if idx % 2 == 1 else _ALT_ROW_FILL
        rec = ds.latest_risk.get(article.id)
        if rec is None:
            values: list[Any] = [
                article.id,
                article.headline,
                None,
                "Not assessed",
                "Not assessed",
                "No persisted risk assessment exists for this article.",
                None,
            ]
        else:
            values = [
                article.id,
                article.headline,
                rec.risk_score,
                rec.risk_level,
                _format_risk_factors_text(rec),
                rec.explanation,
                rec.assessed_at,
            ]
        for col_idx, val in enumerate(values, start=1):
            cell = ws.cell(row=r, column=col_idx)
            _set_cell_value(cell, val)
            cell.fill = fill
            cell.font = _BODY_FONT
            cell.border = _BORDER
            cell.alignment = Alignment(
                horizontal="left",
                vertical="center",
                wrap_text=col_idx in (2, 5, 6),
            )
            if col_idx == 3 and isinstance(val, (int, float)):
                cell.number_format = "0.00"

    last_row = max(header_row, header_row + len(ds.articles))
    if ds.articles:
        rng = f"D{header_row + 1}:D{last_row}"
        ws.conditional_formatting.add(
            rng, CellIsRule(operator="equal", formula=['"Low"'], fill=_POS_FILL)
        )
        ws.conditional_formatting.add(
            rng, CellIsRule(operator="equal", formula=['"Moderate"'], fill=_NEU_FILL)
        )
        ws.conditional_formatting.add(
            rng, CellIsRule(operator="equal", formula=['"High"'], fill=_HIGH_FILL)
        )
        ws.conditional_formatting.add(
            rng, CellIsRule(operator="equal", formula=['"Critical"'], fill=_NEG_FILL)
        )
        ws.conditional_formatting.add(
            rng,
            CellIsRule(operator="equal", formula=['"Insufficient Data"'], fill=_GRAY_FILL),
        )

    ws.freeze_panes = f"A{header_row + 1}"
    ws.auto_filter.ref = f"A{header_row}:{get_column_letter(len(headers))}{last_row}"
    _set_col_widths(ws, [12, 46, 12, 18, 44, 50, 24])


def _build_market_sheet(ws: Worksheet, ds: ReportDataset) -> None:
    headers = [
        "Trading Date",
        "Open (INR)",
        "High (INR)",
        "Low (INR)",
        "Close (INR)",
        "Volume",
        "Data Source",
        "Data Type",
    ]
    _apply_banner(
        ws,
        f"MARKET PERFORMANCE — {ds.company.symbol}",
        f"Persisted OHLCV bars ({ds.start_date.isoformat()} to {ds.end_date.isoformat()}) · Trading dates kept separate from news/assessment timestamps",
        col_span=len(headers),
    )
    header_row = 4
    _style_table_header(ws, header_row, headers)

    for idx, bar in enumerate(ds.market_bars, start=1):
        r = header_row + idx
        fill = _ROW_FILL if idx % 2 == 1 else _ALT_ROW_FILL
        values: list[Any] = [
            bar.recorded_at[:10],
            bar.open_price,
            bar.high_price,
            bar.low_price,
            bar.close_price,
            bar.volume,
            bar.data_source,
            bar.data_type,
        ]
        for col_idx, val in enumerate(values, start=1):
            cell = ws.cell(row=r, column=col_idx)
            _set_cell_value(cell, val)
            cell.fill = fill
            cell.font = _BODY_FONT
            cell.border = _BORDER
            cell.alignment = Alignment(horizontal="left", vertical="center")
            if col_idx in (2, 3, 4, 5) and isinstance(val, (int, float)):
                cell.number_format = "₹#,##0.00"
            elif col_idx == 6 and isinstance(val, (int, float)):
                cell.number_format = "#,##0"

    last_row = max(header_row, header_row + len(ds.market_bars))
    ws.freeze_panes = f"A{header_row + 1}"
    ws.auto_filter.ref = f"A{header_row}:{get_column_letter(len(headers))}{last_row}"

    # Append backend financial analytics summary below the OHLCV table
    analytics_start = last_row + 2
    an = ds.market_analytics
    pm = an.price_metrics if an else {}
    vm = an.volatility_metrics if an else {}
    volm = an.volume_metrics if an else {}
    pv = an.price_volume_analysis if an else {}

    _write_kv_section(
        ws,
        analytics_start,
        "BACKEND FINANCIAL ANALYTICS SUMMARY (FULL PERSISTED SINGLE-SOURCE SERIES)",
        [
            ("Resolved Source / Tier", f"{ds.market_source or 'Unavailable'} / {ds.market_data_type or 'Unavailable'}", None),
            ("Full-Series Observation Count", an.observation_count if an else "Not available", "#,##0"),
            ("Latest Close", pm.get("latest_close_price") if pm.get("latest_close_price") is not None else "Not available", "₹#,##0.00"),
            ("Previous Close", pm.get("previous_close_price") if pm.get("previous_close_price") is not None else "Not available", "₹#,##0.00"),
            ("Daily Return (%)", (pm.get("daily_return_pct") / 100.0) if pm.get("daily_return_pct") is not None else "Not available", "0.00%"),
            ("SMA 5", pm.get("sma_5") if pm.get("sma_5") is not None else "Not available", "₹#,##0.00"),
            ("SMA 10", pm.get("sma_10") if pm.get("sma_10") is not None else "Not available", "₹#,##0.00"),
            ("SMA 20", pm.get("sma_20") if pm.get("sma_20") is not None else "Not available", "₹#,##0.00"),
            ("Daily Volatility", vm.get("daily_volatility") if vm.get("daily_volatility") is not None else "Not available", "0.00%"),
            ("Annualized Volatility (252d)", vm.get("annualized_volatility") if vm.get("annualized_volatility") is not None else "Not available", "0.00%"),
            ("Average Volume", volm.get("average_volume") if volm.get("average_volume") is not None else "Not available", "#,##0"),
            ("Relative Volume", volm.get("relative_volume") if volm.get("relative_volume") is not None else "Not available", "0.00\"x\""),
            ("Price-Volume Regime", str(pv.get("classification") or "Not available").replace("_", " ").title(), None),
            ("|Return|-Volume Pearson r", pv.get("pearson_correlation") if pv.get("pearson_correlation") is not None else "Not available", "0.000"),
        ],
    )
    _set_col_widths(ws, [28, 20, 14, 14, 14, 16, 24, 14])


def _build_methodology_sheet(
    ws: Worksheet, ds: ReportDataset, report_type: str
) -> None:
    _apply_banner(
        ws,
        "METHODOLOGY AND DATA COVERAGE",
        f"{report_type} · {ds.company.symbol} · Generated {ds.generated_at}",
        col_span=2,
    )
    ws.views.sheetView[0].showGridLines = False

    row = 4
    row = _write_kv_section(
        ws,
        row,
        "DATA SOURCES & REPORTING WINDOW",
        [
            ("Company", f"{ds.company.name} ({ds.company.symbol})", None),
            ("Reporting Window", f"Last {ds.period_days} days ({ds.start_date.isoformat()} to {ds.end_date.isoformat()})", None),
            ("News Source", "GET /api/news (persisted SQLite news_articles; GNews free tier 12h delay)", None),
            ("Sentiment Source", "GET /api/sentiment (persisted SQLite sentiment_results; ProsusAI/finbert)", None),
            ("Risk Source", "GET /api/risk (persisted SQLite risk_assessments; explainable weighted signals)", None),
            ("Market Data Source", f"GET /api/market-data ({', '.join(ds.available_market_sources) or 'none available'})", None),
            ("Inference Executed During Export", "No — strictly persisted database records only", None),
        ],
    )

    row = _write_kv_section(
        ws,
        row,
        "COVERAGE & EXCLUSION SUMMARY",
        [
            ("Persisted Articles in Window (Distinct IDs)", ds.total_articles, "#,##0"),
            ("Articles Excluded (Missing published_at)", ds.excluded_missing_published_at, "#,##0"),
            ("Articles Excluded (Outside Date Window)", ds.excluded_outside_window, "#,##0"),
            ("Raw Sentiment Runs Matching Window Articles", ds.total_sentiment_runs_seen, "#,##0"),
            ("Distinct Articles Covered by Sentiment", ds.distinct_sentiment_covered, "#,##0"),
            ("Articles Missing Sentiment Analysis", ds.total_articles - ds.distinct_sentiment_covered, "#,##0"),
            ("Raw Risk Runs Matching Window Articles", ds.total_risk_runs_seen, "#,##0"),
            ("Distinct Articles Covered by Risk Assessment", ds.distinct_risk_covered, "#,##0"),
            ("Articles Missing Risk Assessment", ds.total_articles - ds.distinct_risk_covered, "#,##0"),
            ("Market OHLCV Bars in Window", len(ds.market_bars), "#,##0"),
            ("Multi-Source Market Data Conflict", "Yes (analytics withheld)" if ds.multi_source_warning else "No", None),
        ],
    )

    methodology_pairs: list[tuple[str, Any, str | None]] = [
        ("Latest Record Selection", "Sentiment uses newest (analysed_at, id) per article_id. Risk uses newest (assessed_at, id) per article_id.", None),
        ("News Filtering", "Filtered strictly on article published_at calendar date; missing publication dates are excluded and counted.", None),
        ("Timestamp Separation", "Trading dates (recorded_at) are kept separate from news published_at and analysis/assessment timestamps.", None),
        ("Missing Values Policy", "Missing sentiment/risk records remain blank or labeled 'Not analysed' / 'Not assessed' — never coerced to 0.", None),
        ("Financial Analytics", "Reused verbatim from backend app.services.financial_analytics (single-source isolation, 252 trading days/yr).", None),
    ]
    for idx, note in enumerate(ds.api_notes, start=1):
        methodology_pairs.append((f"API / Source Note {idx}", note, None))
    row = _write_kv_section(ws, row, "CALCULATION METHODOLOGY", methodology_pairs)

    row = _write_kv_section(
        ws,
        row,
        "MANDATORY INTERPRETATION WARNINGS",
        [(f"Warning {i}", text, None) for i, text in enumerate(INTERPRETATION_WARNINGS, start=1)],
    )
    _set_col_widths(ws, [40, 86])


def generate_excel_report(
    dataset: ReportDataset,
    report_type: str = REPORT_TYPE_COMBINED,
) -> bytes:
    """Build an in-memory OpenPyXL `.xlsx` workbook for the selected report type."""
    if report_type not in REPORT_SHEET_MAP:
        allowed = ", ".join(REPORT_TYPES)
        raise ValueError(f"Unsupported report_type '{report_type}'. Must be one of: {allowed}.")

    wb = Workbook()
    # Remove default sheet after creating the ordered report sheets.
    default_ws = wb.active
    sheet_names = REPORT_SHEET_MAP[report_type]

    for name in sheet_names:
        ws = wb.create_sheet(title=name)
        if name == SHEET_EXECUTIVE_SUMMARY:
            _build_executive_summary_sheet(ws, dataset, report_type)
        elif name == SHEET_NEWS_ARTICLES:
            _build_news_sheet(ws, dataset)
        elif name == SHEET_SENTIMENT:
            _build_sentiment_sheet(ws, dataset)
        elif name == SHEET_RISK:
            _build_risk_sheet(ws, dataset)
        elif name == SHEET_MARKET:
            _build_market_sheet(ws, dataset)
        elif name == SHEET_METHODOLOGY:
            _build_methodology_sheet(ws, dataset, report_type)

    wb.remove(default_ws)
    buffer = BytesIO()
    wb.save(buffer)
    return buffer.getvalue()
