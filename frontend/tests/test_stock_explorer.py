"""Unit and Streamlit AppTest tests for Stock Explorer and GET /api/market-data client."""

from __future__ import annotations

from pathlib import Path
import sys
from unittest.mock import MagicMock, patch

import plotly.graph_objects as go
import requests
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
    StockObservationRecord,
)
from components.charts import (  # noqa: E402
    build_price_chart,
    build_volume_chart,
)
from config import COLORS, REFERENCE_COMPANIES  # noqa: E402


def _mock_response(status_code: int, payload: object) -> MagicMock:
    resp = MagicMock(spec=requests.Response)
    resp.status_code = status_code
    resp.ok = 200 <= status_code < 300
    resp.json.return_value = payload
    return resp


def _sample_market_data_payload(symbol: str = "TCS") -> dict:
    return {
        "symbol": symbol,
        "company_id": 3,
        "company_name": symbol,
        "data_type": "historical",
        "data_source": "yahoo_finance_chart",
        "available_sources": ["yahoo_finance_chart"],
        "start_date": "2025-12-18",
        "end_date": "2026-12-18",
        "total": 2,
        "items": [
            {
                "id": 1,
                "company_id": 3,
                "symbol": symbol,
                "company_name": symbol,
                "price": 3960.0,
                "open_price": 3900.0,
                "high_price": 3980.0,
                "low_price": 3890.0,
                "close_price": 3960.0,
                "volume": 1000000,
                "recorded_at": "2026-12-17",
                "collected_at": "2026-12-19T15:45:43Z",
                "data_source": "yahoo_finance_chart",
                "data_type": "historical",
            },
            {
                "id": 2,
                "company_id": 3,
                "symbol": symbol,
                "company_name": symbol,
                "price": 4000.0,
                "open_price": 3950.0,
                "high_price": 4020.0,
                "low_price": 3940.0,
                "close_price": 4000.0,
                "volume": 1500000,
                "recorded_at": "2026-12-18",
                "collected_at": "2026-12-19T15:45:43Z",
                "data_source": "yahoo_finance_chart",
                "data_type": "historical",
            },
        ],
        "analytics": {
            "company_id": 3,
            "data_type": "historical",
            "data_source": "yahoo_finance_chart",
            "observation_count": 2,
            "valid_price_count": 2,
            "duplicate_dates_skipped": 0,
            "latest_recorded_at": "2026-12-18",
            "price_metrics": {
                "latest_close_price": 4000.0,
                "previous_close_price": 3960.0,
                "daily_price_change": 40.0,
                "daily_return_pct": 1.0101,
                "sma_5": 3980.0,
                "sma_10": None,
                "sma_20": None,
            },
            "volatility_metrics": {
                "daily_volatility": 0.012,
                "annualized_volatility": 0.19,
                "return_count": 1,
                "trading_days_assumption": 252,
            },
            "volume_metrics": {
                "latest_volume": 1500000,
                "average_volume": 1250000.0,
                "previous_20_avg_volume": 1000000.0,
                "relative_volume": 1.5,
                "volume_change": 500000,
                "volume_change_pct": 50.0,
                "valid_volume_count": 2,
            },
            "price_volume_analysis": {
                "classification": "high_volume_up",
                "elevated_volume_threshold": 1.2,
                "pearson_correlation": 0.42,
                "paired_observation_count": 1,
                "note": "Correlation does not imply causation.",
            },
        },
    }


def test_list_market_data_parses_payload_and_query_params() -> None:
    session = MagicMock(spec=requests.Session)
    session.request.return_value = _mock_response(200, _sample_market_data_payload("TCS"))
    client = MarketMosaicApiClient(session=session)

    result = client.list_market_data(
        symbol="tcs",
        start_date="2026-12-01",
        end_date="2026-12-18",
        data_type="HISTORICAL",
        data_source="yahoo_finance_chart",
    )

    assert result.ok is True
    assert isinstance(result.data, MarketDataResponse)
    assert result.data.total == 2
    assert result.data.items[1].close_price == 4000.0
    assert result.data.analytics is not None
    assert result.data.analytics.price_metrics["sma_5"] == 3980.0
    _, kwargs = session.request.call_args
    assert kwargs["params"] == {
        "include_analytics": True,
        "symbol": "TCS",
        "start_date": "2026-12-01",
        "end_date": "2026-12-18",
        "data_type": "historical",
        "data_source": "yahoo_finance_chart",
    }


def test_list_market_data_handles_errors_and_malformed_payload() -> None:
    session = MagicMock(spec=requests.Session)
    client = MarketMosaicApiClient(session=session)

    session.request.return_value = _mock_response(404, {"detail": "Company not found"})
    err_404 = client.list_market_data(symbol="UNKNOWN")
    assert err_404.ok is False
    assert err_404.status_code == 404
    assert "Company not found" in (err_404.error or "")

    session.request.return_value = _mock_response(200, {"total": 0})
    err_malformed = client.list_market_data(symbol="TCS")
    assert err_malformed.ok is False
    assert "Malformed" in (err_malformed.error or "")

    mixed_payload = _sample_market_data_payload("TCS")
    mixed_payload["items"] = [mixed_payload["items"][0], "not-a-dict"]
    mixed_payload["total"] = 2
    session.request.return_value = _mock_response(200, mixed_payload)
    err_mixed = client.list_market_data(symbol="TCS")
    assert err_mixed.ok is False
    assert "Malformed market data payload" in (err_mixed.error or "")
    assert "Expected object elements in market data 'items'" in (err_mixed.error or "")


def test_price_and_volume_charts_render_real_data_and_empty_fallbacks() -> None:
    empty_price = build_price_chart("TCS", [], [], "2026-01-01", "2026-12-18")
    empty_vol = build_volume_chart("TCS", [], [], "2026-01-01", "2026-12-18")
    assert isinstance(empty_price, go.Figure)
    assert len(empty_price.layout.annotations) == 1
    assert isinstance(empty_vol, go.Figure)
    assert len(empty_vol.layout.annotations) == 1

    price_fig = build_price_chart(
        "TCS",
        ["2026-12-17", "2026-12-18"],
        [3960.0, 4000.0],
        "2026-12-01",
        "2026-12-18",
        sma_5=3980.0,
        sma_10=3950.0,
        sma_20=None,
    )
    vol_fig = build_volume_chart(
        "TCS",
        ["2026-12-17", "2026-12-18"],
        [1000000, 1500000],
        "2026-12-01",
        "2026-12-18",
    )

    assert price_fig.layout.paper_bgcolor == COLORS["soft_ivory"]
    assert list(price_fig.data[0].y) == [3960.0, 4000.0]
    assert price_fig.data[0].connectgaps is False
    assert len(price_fig.layout.shapes) == 2  # SMA 5 & SMA 10 horizontal lines only
    assert list(vol_fig.data[0].y) == [1000000, 1500000]


def test_stock_explorer_renders_live_data_filters_and_tatamotors_note() -> None:
    app_path = str(FRONTEND_DIR / "app.py")
    live_companies = [CompanyRecord.from_dict(item) for item in REFERENCE_COMPANIES]

    def fake_list_market_data(symbol=None, start_date=None, end_date=None, data_type=None, data_source=None, include_analytics=True):
        parsed = MarketDataResponse.from_dict(_sample_market_data_payload(symbol or "HDFCBANK"))
        return ApiResult(ok=True, data=parsed)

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
            "list_market_data",
            side_effect=fake_list_market_data,
        ) as mock_md,
    ):
        at = AppTest.from_file(app_path, default_timeout=15)
        at.run()
        at.sidebar.button(key="nav_btn_stock_explorer").click().run()
        assert not at.exception
        md_text = "\n".join(m.value for m in at.markdown)
        assert "₹4,000.00" in md_text
        assert "High Volume Up" in md_text
        assert "yahoo_finance_chart" in "\n".join(c.value for c in at.caption)

        # Select TATAMOTORS and verify explicit TMPV.NS demerger note
        at.selectbox(key="stock_explorer_company").select("TATAMOTORS — Tata Motors").run()
        assert not at.exception
        captions = "\n".join(c.value for c in at.caption)
        assert "TMPV.NS" in captions
        assert "NSE/CML/70875" in captions

        # Switch horizon preset to 1M
        at.selectbox(key="stock_explorer_horizon").select("1M").run()
        assert not at.exception
        assert mock_md.call_count >= 3


def test_stock_explorer_empty_error_and_offline_states() -> None:
    app_path = str(FRONTEND_DIR / "app.py")
    live_companies = [CompanyRecord.from_dict(item) for item in REFERENCE_COMPANIES]

    # Empty dataset
    empty_resp = MarketDataResponse(
        symbol="HDFCBANK",
        company_id=1,
        company_name="HDFC Bank",
        data_type="historical",
        data_source=None,
        available_sources=[],
        start_date="2025-12-18",
        end_date="2026-12-18",
        total=0,
        items=[],
        analytics=None,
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
            "list_market_data",
            return_value=ApiResult(ok=True, data=empty_resp),
        ),
    ):
        at_empty = AppTest.from_file(app_path, default_timeout=15)
        at_empty.run()
        at_empty.sidebar.button(key="nav_btn_stock_explorer").click().run()
        assert not at_empty.exception
        assert "No Historical Data Found" in "\n".join(m.value for m in at_empty.markdown)

    # API error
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
            "list_market_data",
            return_value=ApiResult(ok=False, status_code=500, error="DB query failed"),
        ),
    ):
        at_err = AppTest.from_file(app_path, default_timeout=15)
        at_err.run()
        at_err.sidebar.button(key="nav_btn_stock_explorer").click().run()
        assert not at_err.exception
        assert "DB query failed" in "\n".join(m.value for m in at_err.markdown)

    # Backend offline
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
        at_off = AppTest.from_file(app_path, default_timeout=15)
        at_off.run()
        at_off.sidebar.button(key="nav_btn_stock_explorer").click().run()
        assert not at_off.exception
        assert "Market Data Unavailable While Backend Is Offline" in "\n".join(
            m.value for m in at_off.markdown
        )
