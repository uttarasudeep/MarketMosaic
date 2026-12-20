"""Unit and Streamlit AppTest tests for the Phase 5 Analytical Excel Reporting Engine."""

from __future__ import annotations

from datetime import date
from io import BytesIO
from pathlib import Path
import sys
from unittest.mock import patch

from openpyxl import load_workbook
import pytest
from streamlit.testing.v1 import AppTest

FRONTEND_DIR = Path(__file__).resolve().parents[1]
if str(FRONTEND_DIR) not in sys.path:
    sys.path.insert(0, str(FRONTEND_DIR))

from api.client import (  # noqa: E402
    ApiResult,
    CompanyAnalyticsRecord,
    CompanyRecord,
    MarketDataResponse,
    MarketMosaicApiClient,
    NewsArticleRecord,
    NewsListResponse,
    RiskFactorRecord,
    RiskListResponse,
    RiskRecord,
    SentimentListResponse,
    SentimentRecord,
    StockObservationRecord,
)
from config import REFERENCE_COMPANIES  # noqa: E402
from services.excel_reports import (  # noqa: E402
    INTERPRETATION_WARNINGS,
    REPORT_TYPE_COMBINED,
    REPORT_TYPE_FINANCIAL,
    REPORT_TYPE_RISK,
    REPORT_TYPE_SENTIMENT,
    SHEET_EXECUTIVE_SUMMARY,
    SHEET_MARKET,
    SHEET_METHODOLOGY,
    SHEET_NEWS_ARTICLES,
    SHEET_RISK,
    SHEET_SENTIMENT,
    build_report_dataset,
    generate_excel_report,
)


def _company(symbol: str = "TCS", name: str = "TCS") -> CompanyRecord:
    return CompanyRecord(id=3, name=name, symbol=symbol, exchange="NSE", sector="IT")


def _article(
    art_id: int,
    *,
    symbol: str = "TCS",
    headline: str = "Sample headline",
    published_at: str | None = "2026-12-15T06:00:00Z",
    url: str = "https://example.com/article",
) -> NewsArticleRecord:
    return NewsArticleRecord(
        id=art_id,
        company_id=3,
        company_name=symbol,
        company_symbol=symbol,
        headline=headline,
        publisher="Mint",
        content="Snippet",
        article_url=url,
        published_at=published_at,
        collected_at="2026-12-18T10:00:00Z",
    )


def _sentiment(
    rec_id: int,
    article_id: int,
    *,
    label: str = "positive",
    pos: float = 0.8,
    neu: float = 0.1,
    neg: float = 0.1,
    analysed_at: str = "2026-12-16 10:00:00",
    symbol: str = "TCS",
) -> SentimentRecord:
    return SentimentRecord(
        id=rec_id,
        article_id=article_id,
        positive_score=pos,
        negative_score=neg,
        neutral_score=neu,
        predicted_sentiment=label,
        model_name="ProsusAI/finbert",
        analysed_at=analysed_at,
        headline="Sample headline",
        company_id=3,
        company_symbol=symbol,
        company_name=symbol,
    )


def _risk(
    rec_id: int,
    article_id: int,
    *,
    score: float | None = 28.5,
    level: str = "Low",
    assessed_at: str = "2026-12-16T11:00:00Z",
    symbol: str = "TCS",
) -> RiskRecord:
    return RiskRecord(
        id=rec_id,
        article_id=article_id,
        risk_score=score,
        risk_level=level,
        coverage_ratio=0.8,
        min_coverage_threshold=0.5,
        is_sufficient_coverage=True,
        indicators_evaluated=3,
        indicators_unavailable=1,
        evaluated_indicator_names=["publisher_consistency"],
        risk_factors=[
            RiskFactorRecord(
                name="publisher_consistency",
                label="Publisher Consistency",
                status="normal",
                score=20.0,
                weight=0.3,
                effective_weight=0.375,
                weighted_contribution=7.5,
                evidence={},
                reason="Known publisher.",
            )
        ],
        explanation="Low explainable indicator profile.",
        methodology_note="Weighted indicator methodology.",
        assessed_at=assessed_at,
        headline="Sample headline",
        article_url="https://example.com/article",
        publisher="Mint",
        published_at="2026-12-15T06:00:00Z",
        company_id=3,
        company_symbol=symbol,
        company_name=symbol,
    )


def _market_data(
    symbol: str = "TCS",
    *,
    available_sources: list[str] | None = None,
    data_source: str | None = "yahoo_finance_chart",
    data_type: str | None = "historical",
) -> MarketDataResponse:
    sources = available_sources if available_sources is not None else ["yahoo_finance_chart"]
    return MarketDataResponse(
        symbol=symbol,
        company_id=3,
        company_name=symbol,
        data_type=data_type,
        data_source=data_source,
        available_sources=sources,
        start_date="2026-12-01",
        end_date="2026-12-19",
        total=2,
        items=[
            StockObservationRecord(
                id=1,
                company_id=3,
                symbol=symbol,
                company_name=symbol,
                price=3960.0,
                open_price=3900.0,
                high_price=3980.0,
                low_price=3890.0,
                close_price=3960.0,
                volume=1000000,
                recorded_at="2026-12-17",
                data_source="yahoo_finance_chart",
                data_type="historical",
            ),
            StockObservationRecord(
                id=2,
                company_id=3,
                symbol=symbol,
                company_name=symbol,
                price=4000.0,
                open_price=3950.0,
                high_price=4020.0,
                low_price=3940.0,
                close_price=4000.0,
                volume=1500000,
                recorded_at="2026-12-18",
                data_source="yahoo_finance_chart",
                data_type="historical",
            ),
        ],
        analytics=CompanyAnalyticsRecord(
            company_id=3,
            data_type="historical",
            data_source="yahoo_finance_chart",
            observation_count=2,
            valid_price_count=2,
            duplicate_dates_skipped=0,
            latest_recorded_at="2026-12-18",
            price_metrics={
                "latest_close_price": 4000.0,
                "previous_close_price": 3960.0,
                "daily_price_change": 40.0,
                "daily_return_pct": 1.01,
                "sma_5": None,
                "sma_10": None,
                "sma_20": None,
            },
            volatility_metrics={
                "daily_volatility": None,
                "annualized_volatility": None,
                "return_count": 1,
                "trading_days_assumption": 252,
            },
            volume_metrics={
                "latest_volume": 1500000,
                "average_volume": 1250000.0,
                "previous_20_avg_volume": 1000000.0,
                "relative_volume": 1.5,
            },
            price_volume_analysis={
                "classification": "high_volume_up",
                "pearson_correlation": None,
            },
        ),
    )


def _sample_dataset() -> tuple[object, list[NewsArticleRecord]]:
    articles = [
        _article(101, headline="TCS wins cloud deal", published_at="2026-12-15T06:00:00Z", url="https://example.com/101"),
        _article(101, headline="TCS wins cloud deal (dup)", published_at="2026-12-15T06:00:00Z", url="https://example.com/101"),
        _article(102, headline="TCS hiring update", published_at="2026-12-14T08:00:00Z", url="https://example.com/102"),
        _article(103, headline="No pub date article", published_at=None, url="https://example.com/103"),
        _article(104, headline="Old article outside window", published_at="2026-11-01T08:00:00Z", url="https://example.com/104"),
        _article(105, symbol="INFY", headline="Other company article", published_at="2026-12-15T08:00:00Z", url="https://example.com/105"),
    ]
    # Repeated sentiment and risk runs for article 101; article 102 has NEITHER.
    sentiments = [
        _sentiment(1, 101, label="neutral", pos=0.2, neu=0.7, neg=0.1, analysed_at="2026-12-16 10:00:00"),
        _sentiment(2, 101, label="positive", pos=0.85, neu=0.1, neg=0.05, analysed_at="2026-12-16 10:00:00"),
    ]
    risks = [
        _risk(10, 101, score=65.0, level="High", assessed_at="2026-12-16T11:00:00Z"),
        _risk(11, 101, score=22.0, level="Low", assessed_at="2026-12-17T11:00:00Z"),
    ]
    ds = build_report_dataset(
        company=_company("TCS"),
        period_days=20,
        start_date=date(2026, 11, 29),
        end_date=date(2026, 12, 19),
        news_articles=articles,
        sentiment_records=sentiments,
        risk_records=risks,
        market_data=_market_data("TCS"),
        generated_at="2026-12-19 21:30:00 UTC",
    )
    return ds, articles


def test_all_four_report_types_produce_expected_sheets() -> None:
    ds, _ = _sample_dataset()
    expected = {
        REPORT_TYPE_FINANCIAL: [SHEET_EXECUTIVE_SUMMARY, SHEET_MARKET, SHEET_METHODOLOGY],
        REPORT_TYPE_SENTIMENT: [SHEET_EXECUTIVE_SUMMARY, SHEET_NEWS_ARTICLES, SHEET_SENTIMENT, SHEET_METHODOLOGY],
        REPORT_TYPE_RISK: [SHEET_EXECUTIVE_SUMMARY, SHEET_NEWS_ARTICLES, SHEET_RISK, SHEET_METHODOLOGY],
        REPORT_TYPE_COMBINED: [
            SHEET_EXECUTIVE_SUMMARY,
            SHEET_NEWS_ARTICLES,
            SHEET_SENTIMENT,
            SHEET_RISK,
            SHEET_MARKET,
            SHEET_METHODOLOGY,
        ],
    }

    for rtype, sheets in expected.items():
        xlsx_bytes = generate_excel_report(ds, report_type=rtype)
        wb = load_workbook(BytesIO(xlsx_bytes))
        assert wb.sheetnames == sheets


def test_filtering_deduplication_latest_selection_and_distinct_coverage() -> None:
    ds, _ = _sample_dataset()

    # Only articles 101 and 102 remain (101 deduped, 103 missing date, 104 outside window, 105 INFY)
    assert [a.id for a in ds.articles] == [101, 102]
    assert ds.excluded_missing_published_at == 1
    assert ds.excluded_outside_window == 1

    # Distinct coverage = 1 of 2, even though 2 raw runs exist for each
    assert ds.total_sentiment_runs_seen == 2
    assert ds.distinct_sentiment_covered == 1
    assert ds.latest_sentiment[101].id == 2
    assert ds.latest_sentiment[101].predicted_sentiment == "positive"

    assert ds.total_risk_runs_seen == 2
    assert ds.distinct_risk_covered == 1
    assert ds.latest_risk[101].id == 11
    assert ds.latest_risk[101].risk_level == "Low"


def test_missing_analyses_formatting_hyperlinks_and_warnings() -> None:
    ds, _ = _sample_dataset()
    xlsx_bytes = generate_excel_report(ds, report_type=REPORT_TYPE_COMBINED)
    wb = load_workbook(BytesIO(xlsx_bytes))

    # News Articles: hyperlinks, freeze panes, auto-filter
    ws_news = wb[SHEET_NEWS_ARTICLES]
    assert ws_news.freeze_panes == "A5"
    assert ws_news.auto_filter.ref == "A4:F6"
    assert ws_news["F5"].hyperlink is not None
    assert ws_news["F5"].hyperlink.target == "https://example.com/101"

    # Sentiment Analysis: latest record for 101, blank/Not analysed for 102 (never 0)
    ws_sent = wb[SHEET_SENTIMENT]
    assert ws_sent["G5"].value == "positive"
    assert ws_sent["D5"].number_format == "0.0000"
    assert ws_sent["D6"].value is None
    assert ws_sent["G6"].value == "Not analysed"
    assert len(ws_sent.conditional_formatting) >= 1

    # Risk Assessment: latest record for 101, blank/Not assessed for 102 (never 0)
    ws_risk = wb[SHEET_RISK]
    assert ws_risk["C5"].value == 22.0
    assert ws_risk["D5"].value == "Low"
    assert ws_risk["C6"].value is None
    assert ws_risk["D6"].value == "Not assessed"
    assert len(ws_risk.conditional_formatting) >= 1

    # Market Performance: INR formatting and volume formatting
    ws_mkt = wb[SHEET_MARKET]
    assert ws_mkt["B5"].number_format == "₹#,##0.00"
    assert ws_mkt["F5"].number_format == "#,##0"

    # Mandatory warnings present on Methodology sheet
    meth_text = "\n".join(
        str(cell.value)
        for row in wb[SHEET_METHODOLOGY].iter_rows()
        for cell in row
        if cell.value is not None
    )
    for warning in INTERPRETATION_WARNINGS:
        assert warning in meth_text


def test_multi_source_market_data_withholds_mixed_analytics_and_handles_empty_dataset() -> None:
    ambiguous_md = _market_data(
        "TCS",
        available_sources=["source_a", "source_b"],
        data_source=None,
    )
    ds_ambig = build_report_dataset(
        company=_company("TCS"),
        period_days=5,
        start_date=date(2026, 12, 14),
        end_date=date(2026, 12, 19),
        news_articles=[],
        sentiment_records=[],
        risk_records=[],
        market_data=ambiguous_md,
    )
    assert ds_ambig.multi_source_warning is True
    assert ds_ambig.market_bars == []
    assert ds_ambig.market_analytics is None

    xlsx_bytes = generate_excel_report(ds_ambig, report_type=REPORT_TYPE_COMBINED)
    wb = load_workbook(BytesIO(xlsx_bytes))
    assert wb.sheetnames == [
        SHEET_EXECUTIVE_SUMMARY,
        SHEET_NEWS_ARTICLES,
        SHEET_SENTIMENT,
        SHEET_RISK,
        SHEET_MARKET,
        SHEET_METHODOLOGY,
    ]


def test_invalid_report_type_raises_value_error() -> None:
    ds, _ = _sample_dataset()
    with pytest.raises(ValueError):
        generate_excel_report(ds, report_type="Unknown Report")


def test_reports_page_generates_xlsx_without_running_inference() -> None:
    app_path = str(FRONTEND_DIR / "app.py")
    live_companies = [CompanyRecord.from_dict(item) for item in REFERENCE_COMPANIES]

    with (
        patch.object(
            MarketMosaicApiClient,
            "check_health",
            return_value=ApiResult(ok=True, data={"status": "ok", "version": "0.1.0"}),
        ),
        patch.object(
            MarketMosaicApiClient,
            "list_companies",
            return_value=ApiResult(ok=True, data=live_companies),
        ),
        patch.object(
            MarketMosaicApiClient,
            "list_news",
            return_value=ApiResult(
                ok=True,
                data=NewsListResponse(
                    total=1,
                    limit=100,
                    offset=0,
                    items=[_article(101, symbol="HDFCBANK", published_at=date.today().isoformat() + "T06:00:00Z")],
                ),
            ),
        ),
        patch.object(
            MarketMosaicApiClient,
            "list_sentiment_results",
            return_value=ApiResult(
                ok=True,
                data=SentimentListResponse(total=0, limit=100, offset=0, items=[]),
            ),
        ),
        patch.object(
            MarketMosaicApiClient,
            "list_risk_assessments",
            return_value=ApiResult(
                ok=True,
                data=RiskListResponse(total=0, limit=100, offset=0, items=[]),
            ),
        ),
        patch.object(
            MarketMosaicApiClient,
            "list_market_data",
            return_value=ApiResult(ok=True, data=_market_data("HDFCBANK")),
        ),
        patch.object(MarketMosaicApiClient, "analyse_article") as mock_sent_infer,
        patch.object(MarketMosaicApiClient, "analyse_article_risk") as mock_risk_infer,
    ):
        at = AppTest.from_file(app_path, default_timeout=15)
        at.run()
        at.sidebar.button(key="nav_btn_reports").click().run()
        assert not at.exception
        mock_sent_infer.assert_not_called()
        mock_risk_infer.assert_not_called()
        assert at.selectbox(key="reports_report_type").value == REPORT_TYPE_COMBINED
        assert at.selectbox(key="reports_period_days").value == 20


def test_formula_injection_is_neutralized_across_all_sheets_and_hyperlinks_restricted() -> None:
    malicious_articles = [
        NewsArticleRecord(
            id=201,
            company_id=3,
            company_name="TCS",
            company_symbol="TCS",
            headline='=CMD|\' /C calc\'!A0',
            publisher="+EvilPublisher",
            content="Snippet",
            article_url="=HYPERLINK(\"https://evil.example\",\"click\")",
            published_at="2026-12-15T06:00:00Z",
            collected_at="2026-12-18T10:00:00Z",
        ),
        NewsArticleRecord(
            id=202,
            company_id=3,
            company_name="TCS",
            company_symbol="TCS",
            headline="-10+20",
            publisher="@MentionPub",
            content="Snippet",
            article_url="https://example.com/safe-202",
            published_at="2026-12-16T06:00:00Z",
            collected_at="2026-12-18T10:00:00Z",
        ),
    ]
    malicious_risk = [
        RiskRecord(
            id=99,
            article_id=201,
            risk_score=45.0,
            risk_level="Moderate",
            coverage_ratio=0.75,
            min_coverage_threshold=0.5,
            is_sufficient_coverage=True,
            indicators_evaluated=2,
            indicators_unavailable=1,
            evaluated_indicator_names=["factor_a"],
            risk_factors=[
                RiskFactorRecord(
                    name="factor_a",
                    label="=SUM(1,2)",
                    status="suspicious",
                    score=45.0,
                    weight=0.5,
                    effective_weight=0.5,
                    weighted_contribution=22.5,
                    evidence={},
                    reason="@reason",
                )
            ],
            explanation="-explanation formula attempt",
            methodology_note="note",
            assessed_at="2026-12-17T11:00:00Z",
            headline='=CMD|\' /C calc\'!A0',
            article_url="=HYPERLINK(\"https://evil.example\",\"click\")",
            publisher="+EvilPublisher",
            published_at="2026-12-15T06:00:00Z",
            company_id=3,
            company_symbol="TCS",
            company_name="TCS",
        )
    ]
    ds = build_report_dataset(
        company=_company("TCS"),
        period_days=20,
        start_date=date(2026, 11, 29),
        end_date=date(2026, 12, 19),
        news_articles=malicious_articles,
        sentiment_records=[],
        risk_records=malicious_risk,
        market_data=_market_data("TCS"),
        api_notes=["+Injected API note"],
    )

    xlsx_bytes = generate_excel_report(ds, report_type=REPORT_TYPE_COMBINED)
    wb = load_workbook(BytesIO(xlsx_bytes))

    # No cell anywhere in the workbook may be stored as an Excel formula ('f').
    for sheet_name in wb.sheetnames:
        ws = wb[sheet_name]
        for row in ws.iter_rows():
            for cell in row:
                assert cell.data_type != "f", (
                    f"Unexpected formula cell at {sheet_name}!{cell.coordinate}: {cell.value!r}"
                )

    ws_news = wb[SHEET_NEWS_ARTICLES]
    # Articles sorted newest first: 202 (row 5), 201 (row 6)
    assert ws_news["C5"].data_type == "s"
    assert ws_news["C5"].value == "'-10+20"
    assert ws_news["D5"].value == "'@MentionPub"
    assert ws_news["F5"].hyperlink is not None
    assert ws_news["F5"].hyperlink.target == "https://example.com/safe-202"

    assert ws_news["C6"].data_type == "s"
    assert ws_news["C6"].value.startswith("'=")
    assert ws_news["D6"].value == "'+EvilPublisher"
    assert ws_news["F6"].value.startswith("'=")
    assert ws_news["F6"].hyperlink is None

    ws_risk = wb[SHEET_RISK]
    assert ws_risk["C6"].value == 45.0  # Numeric score preserved
    assert ws_risk["E6"].value.startswith("'=")
    assert ws_risk["F6"].value == "'-explanation formula attempt"

    ws_meth = wb[SHEET_METHODOLOGY]
    meth_values = [
        cell.value
        for row in ws_meth.iter_rows()
        for cell in row
        if isinstance(cell.value, str)
    ]
    assert "'+Injected API note" in meth_values

    ws_mkt = wb[SHEET_MARKET]
    assert ws_mkt["B5"].value == 3900.0
    assert ws_mkt["B5"].number_format == "₹#,##0.00"


@pytest.mark.parametrize(
    "raw",
    [
        "=SUM(1,2)",
        "+1+2",
        "-10+20",
        "@SUM(1,2)",
        "\t=SUM(1,2)",
        "\t+1+2",
        "\t-10",
        "\t@cmd",
        "\n=SUM(1,2)",
        "\n+1+2",
        "\n-10",
        "\n@cmd",
        "\r=SUM(1,2)",
        "\r+1+2",
        "\r-10",
        "\r@cmd",
        "   \t\r\n=SUM(1,2)",
        "\x00 \n+1",
        "\v\f @mention",
        "\u00a0\t-5",
    ],
)
def test_neutralize_formula_text_handles_leading_whitespace_and_control_chars(
    raw: str,
) -> None:
    from services.excel_reports import _neutralize_formula_text

    result = _neutralize_formula_text(raw)
    assert result == f"'{raw}"


@pytest.mark.parametrize(
    "raw",
    [
        "Normal headline",
        "  Regular text with spaces",
        "\nIndented text without formula trigger",
        "Revenue = 100 + 20 - 5",
        "",
    ],
)
def test_neutralize_formula_text_preserves_safe_strings(raw: str) -> None:
    from services.excel_reports import _neutralize_formula_text

    assert _neutralize_formula_text(raw) == raw
