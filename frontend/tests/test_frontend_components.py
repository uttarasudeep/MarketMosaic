"""Component, chart, Excel workbook, and Streamlit AppTest verification."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path
import sys
from unittest.mock import patch

from openpyxl import load_workbook
import plotly.graph_objects as go
from streamlit.testing.v1 import AppTest

FRONTEND_DIR = Path(__file__).resolve().parents[1]
if str(FRONTEND_DIR) not in sys.path:
    sys.path.insert(0, str(FRONTEND_DIR))

from api.client import (  # noqa: E402
    ApiResult,
    CompanyRecord,
    MarketMosaicApiClient,
    NewsArticleRecord,
    NewsListResponse,
    RiskListResponse,
    SentimentListResponse,
)
from app import load_frontend_context  # noqa: E402
from components.charts import (  # noqa: E402
    build_prepared_price_chart,
    build_prepared_risk_factors_chart,
    build_prepared_sentiment_distribution_chart,
    build_prepared_sentiment_trend_chart,
    build_prepared_volume_chart,
)
from config import COLORS, NAV_ITEMS, REFERENCE_COMPANIES, STYLES_PATH  # noqa: E402
from pages.reports import build_company_registry_workbook  # noqa: E402


def test_load_frontend_context_falls_back_cleanly_when_offline() -> None:
    class OfflineClient(MarketMosaicApiClient):
        def check_health(self) -> ApiResult[dict[str, str]]:
            return ApiResult(ok=False, error="Connection refused", is_connection_error=True)

        def list_companies(self) -> ApiResult[list[CompanyRecord]]:
            return ApiResult(ok=False, error="Connection refused", is_connection_error=True)

    ctx = load_frontend_context(client=OfflineClient())

    assert ctx.backend_online is False
    assert len(ctx.companies) == len(REFERENCE_COMPANIES) == 8
    assert [c.symbol for c in ctx.companies] == [
        "HDFCBANK",
        "ICICIBANK",
        "TCS",
        "INFY",
        "RELIANCE",
        "TATAMOTORS",
        "ITC",
        "SUNPHARMA",
    ]


def test_load_frontend_context_uses_live_backend_when_available() -> None:
    sample = [
        CompanyRecord(
            id=1,
            name="HDFC Bank",
            symbol="HDFCBANK",
            exchange="NSE",
            sector="Financial Services",
            created_at="2026-12-16",
        )
    ]

    class OnlineClient(MarketMosaicApiClient):
        def check_health(self) -> ApiResult[dict[str, str]]:
            return ApiResult(ok=True, data={"status": "ok", "version": "0.1.0"})

        def list_companies(self) -> ApiResult[list[CompanyRecord]]:
            return ApiResult(ok=True, data=sample)

    ctx = load_frontend_context(client=OnlineClient())

    assert ctx.backend_online is True
    assert ctx.backend_error is None
    assert ctx.companies == sample


def test_prepared_plotly_charts_use_design_tokens_and_no_fake_series() -> None:
    price_fig = build_prepared_price_chart("HDFCBANK", "2026-09-01", "2026-12-01")
    volume_fig = build_prepared_volume_chart("HDFCBANK", "2026-09-01", "2026-12-01")
    sent_dist = build_prepared_sentiment_distribution_chart("HDFCBANK")
    sent_trend = build_prepared_sentiment_trend_chart("HDFCBANK")
    risk_fig = build_prepared_risk_factors_chart("HDFCBANK")

    for fig in (price_fig, volume_fig, sent_dist, sent_trend, risk_fig):
        assert isinstance(fig, go.Figure)
        assert fig.layout.paper_bgcolor == COLORS["soft_ivory"]
        assert fig.layout.plot_bgcolor == COLORS["soft_ivory"]

    # Ensure price and volume traces contain zero fabricated points
    assert len(price_fig.data[0].x) == 0
    assert len(volume_fig.data[0].x) == 0
    assert list(sent_dist.data[0].y) == [0, 0, 0]
    assert list(risk_fig.data[0].x) == [0, 0, 0, 0]


def test_build_company_registry_workbook_creates_valid_xlsx() -> None:
    companies = [CompanyRecord.from_dict(item) for item in REFERENCE_COMPANIES]
    xlsx_bytes = build_company_registry_workbook(companies, generated_at="2026-12-16 12:00 UTC")

    wb = load_workbook(BytesIO(xlsx_bytes))
    ws = wb["Tracked NSE Companies"]

    headers = [ws.cell(row=4, column=col).value for col in range(1, 7)]
    assert headers == ["ID", "Company Name", "Symbol", "Exchange", "Sector", "Created At"]
    assert ws["A1"].value == "MARKETMOSAIC — TRACKED ISSUER REGISTRY"
    assert ws["B5"].value == "HDFC Bank"
    assert ws["C5"].value == "HDFCBANK"
    assert ws["C12"].value == "SUNPHARMA"


def test_load_frontend_context_preserves_empty_company_list_when_online() -> None:
    class EmptyOnlineClient(MarketMosaicApiClient):
        def check_health(self) -> ApiResult[dict[str, str]]:
            return ApiResult(ok=True, data={"status": "ok", "version": "0.1.0"})

        def list_companies(self) -> ApiResult[list[CompanyRecord]]:
            return ApiResult(ok=True, data=[])

    ctx = load_frontend_context(client=EmptyOnlineClient())

    assert ctx.backend_online is True
    assert ctx.companies == []


def test_streamlit_app_navigates_all_pages_without_errors_when_offline() -> None:
    app_path = str(FRONTEND_DIR / "app.py")
    with (
        patch.object(
            MarketMosaicApiClient,
            "check_health",
            return_value=ApiResult(ok=False, error="Offline test", is_connection_error=True),
        ),
        patch.object(
            MarketMosaicApiClient,
            "list_companies",
            return_value=ApiResult(ok=False, error="Offline test", is_connection_error=True),
        ),
    ):
        at = AppTest.from_file(app_path, default_timeout=15)
        at.run()
        assert not at.exception
        rendered_md = "\n".join(m.value for m in at.markdown)
        assert "Backend Connection Unavailable" in rendered_md
        assert "HDFCBANK" in rendered_md

        for nav_item in NAV_ITEMS:
            btn = at.sidebar.button(key=f"nav_btn_{nav_item.key}")
            btn.click().run()
            assert not at.exception


def test_streamlit_app_renders_online_companies_and_reports_state() -> None:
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
                data=NewsListResponse(total=0, limit=10, offset=0, items=[]),
            ),
        ),
        patch.object(
            MarketMosaicApiClient,
            "list_sentiment_results",
            return_value=ApiResult(
                ok=True,
                data=SentimentListResponse(total=0, limit=1, offset=0, items=[]),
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
    ):
        at = AppTest.from_file(app_path, default_timeout=15)
        at.run()
        assert not at.exception
        dashboard_md = "\n".join(m.value for m in at.markdown)
        assert "Backend Connected" in dashboard_md

        # Verify Stock Explorer company selector reflects live companies and updates dossier
        at.sidebar.button(key="nav_btn_stock_explorer").click().run()
        assert not at.exception
        selector = at.selectbox(key="stock_explorer_company")
        assert len(selector.options) == 8
        selector.select("TCS — TCS").run()
        assert not at.exception
        stock_md = "\n".join(m.value for m in at.markdown)
        assert "TCS" in stock_md

        # Navigate through remaining pages while backend is online
        for nav_item in NAV_ITEMS:
            btn = at.sidebar.button(key=f"nav_btn_{nav_item.key}")
            btn.click().run()
            assert not at.exception


def test_streamlit_app_handles_empty_company_list_gracefully() -> None:
    app_path = str(FRONTEND_DIR / "app.py")
    with (
        patch.object(
            MarketMosaicApiClient,
            "check_health",
            return_value=ApiResult(ok=True, data={"status": "ok", "version": "0.1.0"}),
        ),
        patch.object(
            MarketMosaicApiClient,
            "list_companies",
            return_value=ApiResult(ok=True, data=[]),
        ),
    ):
        at = AppTest.from_file(app_path, default_timeout=15)
        at.run()
        assert not at.exception
        assert "No Tracked Companies Returned" in "\n".join(m.value for m in at.markdown)

        at.sidebar.button(key="nav_btn_stock_explorer").click().run()
        assert not at.exception
        assert "No Companies Available" in "\n".join(m.value for m in at.markdown)


def test_news_explorer_renders_articles_filters_search_empty_and_error_states() -> None:
    app_path = str(FRONTEND_DIR / "app.py")
    live_companies = [CompanyRecord.from_dict(item) for item in REFERENCE_COMPANIES]
    sample_articles = [
        NewsArticleRecord(
            id=1,
            company_id=1,
            company_name="HDFC Bank",
            company_symbol="HDFCBANK",
            headline="HDFC Bank expands digital retail banking",
            publisher="Mint",
            content="Retail banking growth continues.",
            article_url="https://example.com/hdfc-digital",
            published_at="2026-12-17T06:00:00Z",
            collected_at="2026-12-17T10:00:00Z",
        ),
        NewsArticleRecord(
            id=2,
            company_id=3,
            company_name="TCS",
            company_symbol="TCS",
            headline="TCS signs multi-year AI modernization deal",
            publisher="Economic Times",
            content="Enterprise cloud transformation.",
            article_url="https://example.com/tcs-ai",
            published_at="2026-12-17T07:00:00Z",
            collected_at="2026-12-17T10:00:00Z",
        ),
    ]

    def fake_list_news(
        symbol: str | None = None,
        q: str | None = None,
        publisher: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> ApiResult[NewsListResponse]:
        items = list(sample_articles)
        if symbol:
            items = [item for item in items if item.company_symbol == symbol]
        if q:
            items = [
                item
                for item in items
                if q.lower() in item.headline.lower()
                or (item.content and q.lower() in item.content.lower())
            ]
        return ApiResult(
            ok=True,
            data=NewsListResponse(total=len(items), limit=limit, offset=offset, items=items),
        )

    # 1. Successful rendering, company filter, and search filter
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
        patch.object(MarketMosaicApiClient, "list_news", side_effect=fake_list_news),
    ):
        at = AppTest.from_file(app_path, default_timeout=15)
        at.run()
        at.sidebar.button(key="nav_btn_news_explorer").click().run()
        assert not at.exception
        news_md = "\n".join(m.value for m in at.markdown)
        assert "HDFC Bank expands digital retail banking" in news_md
        assert "TCS signs multi-year AI modernization deal" in news_md

        # Filter by company HDFCBANK
        at.selectbox(key="news_company_filter").select("HDFCBANK — HDFC Bank").run()
        assert not at.exception
        filtered_md = "\n".join(m.value for m in at.markdown)
        assert "HDFC Bank expands digital retail banking" in filtered_md
        assert "TCS signs multi-year AI modernization deal" not in filtered_md

        # Search query with no match -> empty filter state
        at.text_input(key="news_keyword_search").set_value("nonexistent-topic").run()
        assert not at.exception
        assert "No Stored Articles Match Your Filters" in "\n".join(m.value for m in at.markdown)

    # 2. Empty persisted news repository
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
                data=NewsListResponse(total=0, limit=10, offset=0, items=[]),
            ),
        ),
        patch.object(
            MarketMosaicApiClient,
            "list_sentiment_results",
            return_value=ApiResult(
                ok=True,
                data=SentimentListResponse(total=0, limit=1, offset=0, items=[]),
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
    ):
        at_empty = AppTest.from_file(app_path, default_timeout=15)
        at_empty.run()
        at_empty.sidebar.button(key="nav_btn_news_explorer").click().run()
        assert not at_empty.exception
        assert "No Financial News Articles Stored Yet" in "\n".join(
            m.value for m in at_empty.markdown
        )

    # 3. API failure state on GET /api/news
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
            return_value=ApiResult(ok=False, status_code=500, error="Backend DB failure"),
        ),
    ):
        at_err = AppTest.from_file(app_path, default_timeout=15)
        at_err.run()
        at_err.sidebar.button(key="nav_btn_news_explorer").click().run()
        assert not at_err.exception
        err_md = "\n".join(m.value for m in at_err.markdown)
        assert "Unable to Retrieve Persisted News" in err_md
        assert "Backend DB failure" in err_md


def test_sidebar_css_enforces_burgundy_button_contrast_tokens() -> None:
    css = STYLES_PATH.read_text(encoding="utf-8")

    assert "--mm-wine-button: #69434A;" in css
    assert "--mm-dusty-wine: #854C54;" in css
    assert "--mm-antique-gold: #B99B70;" in css
    assert "--mm-pure-white: #FFFFFF;" in css
    assert "stBaseButton-secondary" in css
    assert "stBaseButton-primary" in css
    assert "[data-testid=\"stTooltipHoverTarget\"]" in css
    assert "[data-testid=\"stMain\"]" in css
    assert "[data-testid=\"stMainBlockContainer\"]" in css
    assert "[data-testid=\"stSidebar\"] .stButton > button" not in css
    assert ".main .stButton > button" not in css


def test_dashboard_displays_live_telemetry_counts_and_recent_news() -> None:
    app_path = str(FRONTEND_DIR / "app.py")
    live_companies = [CompanyRecord.from_dict(item) for item in REFERENCE_COMPANIES]
    sample_article = NewsArticleRecord(
        id=35,
        company_id=5,
        company_name="Reliance Industries",
        company_symbol="RELIANCE",
        headline="Reliance expands renewable energy capacity",
        publisher="Mint",
        content="Capacity expansion across solar units.",
        article_url="https://example.com/reliance-solar",
        published_at="2026-12-18T06:00:00Z",
        collected_at="2026-12-18T18:00:00Z",
    )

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
                data=NewsListResponse(total=74, limit=100, offset=0, items=[sample_article]),
            ),
        ),
        patch.object(
            MarketMosaicApiClient,
            "list_sentiment_results",
            return_value=ApiResult(
                ok=True,
                data=SentimentListResponse(total=2, limit=1, offset=0, items=[]),
            ),
        ),
        patch.object(
            MarketMosaicApiClient,
            "list_risk_assessments",
            return_value=ApiResult(
                ok=True,
                data=RiskListResponse(total=4, limit=1, offset=0, items=[]),
            ),
        ),
    ):
        at = AppTest.from_file(app_path, default_timeout=15)
        at.run()
        assert not at.exception
        rendered_md = "\n".join(m.value for m in at.markdown)
        assert "74 Articles" in rendered_md
        assert "2 / 4" in rendered_md
        assert "Reliance expands renewable energy capacity" in rendered_md
        assert "GNews ingestion adapter awaiting backend integration" not in rendered_md
        assert "News Adapter Pending" not in rendered_md
        assert "Historical OHLCV &amp; Analytics Available" in rendered_md
        assert "Historical Stock Retrieval Pending" not in rendered_md


def test_dashboard_offline_state_hides_live_telemetry_claims() -> None:
    app_path = str(FRONTEND_DIR / "app.py")
    with (
        patch.object(
            MarketMosaicApiClient,
            "check_health",
            return_value=ApiResult(ok=False, error="Connection refused", is_connection_error=True),
        ),
        patch.object(
            MarketMosaicApiClient,
            "list_companies",
            return_value=ApiResult(ok=False, error="Connection refused", is_connection_error=True),
        ),
    ):
        at = AppTest.from_file(app_path, default_timeout=15)
        at.run()
        assert not at.exception
        rendered_md = "\n".join(m.value for m in at.markdown)
        assert "Backend Offline · Fallback View" in rendered_md
        assert "News Feed Offline" in rendered_md
        assert "Connect backend to query GET /api/news" in rendered_md
        assert "Connect backend to query sentiment &amp; risk history" in rendered_md or (
            "Connect backend to query sentiment & risk history" in rendered_md
        )
        assert "Reference Only · Backend Offline" in rendered_md


def test_dashboard_handles_news_api_failure_while_online() -> None:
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
            return_value=ApiResult(ok=False, status_code=500, error="News DB error"),
        ),
        patch.object(
            MarketMosaicApiClient,
            "list_sentiment_results",
            return_value=ApiResult(
                ok=True,
                data=SentimentListResponse(total=2, limit=1, offset=0, items=[]),
            ),
        ),
        patch.object(
            MarketMosaicApiClient,
            "list_risk_assessments",
            return_value=ApiResult(
                ok=True,
                data=RiskListResponse(total=4, limit=1, offset=0, items=[]),
            ),
        ),
    ):
        at = AppTest.from_file(app_path, default_timeout=15)
        at.run()
        assert not at.exception
        rendered_md = "\n".join(m.value for m in at.markdown)
        assert "News Coverage Unavailable" in rendered_md
        assert "Unable to retrieve count from GET /api/news" in rendered_md
        assert "2 / 4" in rendered_md
        assert "News · OHLCV Pending" not in rendered_md


def test_dashboard_omits_per_company_news_counts_when_results_are_partial() -> None:
    app_path = str(FRONTEND_DIR / "app.py")
    live_companies = [CompanyRecord.from_dict(item) for item in REFERENCE_COMPANIES]
    sample_article = NewsArticleRecord(
        id=1,
        company_id=1,
        company_name="HDFC Bank",
        company_symbol="HDFCBANK",
        headline="Sample partial batch article",
        publisher="Mint",
        content="Snippet.",
        article_url="https://example.com/partial-1",
        published_at="2026-12-18T06:00:00Z",
        collected_at="2026-12-18T18:00:00Z",
    )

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
                data=NewsListResponse(total=125, limit=100, offset=0, items=[sample_article]),
            ),
        ),
        patch.object(
            MarketMosaicApiClient,
            "list_sentiment_results",
            return_value=ApiResult(
                ok=True,
                data=SentimentListResponse(total=2, limit=1, offset=0, items=[]),
            ),
        ),
        patch.object(
            MarketMosaicApiClient,
            "list_risk_assessments",
            return_value=ApiResult(
                ok=True,
                data=RiskListResponse(total=4, limit=1, offset=0, items=[]),
            ),
        ),
    ):
        at = AppTest.from_file(app_path, default_timeout=15)
        at.run()
        assert not at.exception
        rendered_md = "\n".join(m.value for m in at.markdown)
        assert "125 Articles" in rendered_md
        assert "1 News · OHLCV Pending" not in rendered_md
        assert "0 News · OHLCV Pending" not in rendered_md
        assert "Registered · OHLCV Pending" in rendered_md


def test_dashboard_handles_partial_sentiment_and_risk_api_failures() -> None:
    app_path = str(FRONTEND_DIR / "app.py")
    live_companies = [CompanyRecord.from_dict(item) for item in REFERENCE_COMPANIES]

    # Sentiment fails, Risk succeeds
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
                data=NewsListResponse(total=0, limit=100, offset=0, items=[]),
            ),
        ),
        patch.object(
            MarketMosaicApiClient,
            "list_sentiment_results",
            return_value=ApiResult(ok=False, status_code=503, error="Sentiment unavailable"),
        ),
        patch.object(
            MarketMosaicApiClient,
            "list_risk_assessments",
            return_value=ApiResult(
                ok=True,
                data=RiskListResponse(total=4, limit=1, offset=0, items=[]),
            ),
        ),
    ):
        at_sent_fail = AppTest.from_file(app_path, default_timeout=15)
        at_sent_fail.run()
        assert not at_sent_fail.exception
        assert "N/A / 4" in "\n".join(m.value for m in at_sent_fail.markdown)

    # Sentiment succeeds, Risk fails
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
                data=NewsListResponse(total=0, limit=100, offset=0, items=[]),
            ),
        ),
        patch.object(
            MarketMosaicApiClient,
            "list_sentiment_results",
            return_value=ApiResult(
                ok=True,
                data=SentimentListResponse(total=2, limit=1, offset=0, items=[]),
            ),
        ),
        patch.object(
            MarketMosaicApiClient,
            "list_risk_assessments",
            return_value=ApiResult(ok=False, status_code=500, error="Risk DB error"),
        ),
    ):
        at_risk_fail = AppTest.from_file(app_path, default_timeout=15)
        at_risk_fail.run()
        assert not at_risk_fail.exception
        assert "2 / N/A" in "\n".join(m.value for m in at_risk_fail.markdown)
