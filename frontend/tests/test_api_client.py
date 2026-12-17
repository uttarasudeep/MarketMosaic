"""Unit tests for the MarketMosaic FastAPI HTTP client."""

from __future__ import annotations

from pathlib import Path
import sys
from unittest.mock import MagicMock

import requests

FRONTEND_DIR = Path(__file__).resolve().parents[1]
if str(FRONTEND_DIR) not in sys.path:
    sys.path.insert(0, str(FRONTEND_DIR))

from api.client import CompanyRecord, MarketMosaicApiClient  # noqa: E402


def _mock_response(
    status_code: int = 200,
    json_data: object = None,
    json_error: bool = False,
) -> MagicMock:
    response = MagicMock(spec=requests.Response)
    response.status_code = status_code
    response.ok = 200 <= status_code < 300
    if json_error:
        response.json.side_effect = ValueError("Invalid JSON")
    else:
        response.json.return_value = json_data
    return response


def test_check_health_success() -> None:
    session = MagicMock(spec=requests.Session)
    session.request.return_value = _mock_response(
        200, {"status": "ok", "environment": "development", "version": "0.1.0"}
    )
    client = MarketMosaicApiClient(base_url="http://127.0.0.1:8000", session=session)

    result = client.check_health()

    assert result.ok is True
    assert result.data == {
        "status": "ok",
        "environment": "development",
        "version": "0.1.0",
    }
    session.request.assert_called_once()


def test_connection_error_returns_predictable_failure() -> None:
    session = MagicMock(spec=requests.Session)
    session.request.side_effect = requests.ConnectionError("refused")
    client = MarketMosaicApiClient(base_url="http://127.0.0.1:8000", session=session)

    result = client.list_companies()

    assert result.ok is False
    assert result.is_connection_error is True
    assert result.data is None
    assert "Cannot reach MarketMosaic backend" in (result.error or "")


def test_timeout_returns_predictable_failure() -> None:
    session = MagicMock(spec=requests.Session)
    session.request.side_effect = requests.Timeout("timed out")
    client = MarketMosaicApiClient(base_url="http://127.0.0.1:8000", timeout=2.5, session=session)

    result = client.check_health()

    assert result.ok is False
    assert result.is_connection_error is True
    assert "timed out" in (result.error or "")


def test_list_companies_parses_backend_payload() -> None:
    session = MagicMock(spec=requests.Session)
    session.request.return_value = _mock_response(
        200,
        [
            {
                "id": 1,
                "name": "HDFC Bank",
                "symbol": "HDFCBANK",
                "exchange": "NSE",
                "sector": "Financial Services",
                "created_at": "2026-12-16 10:00:00",
            },
            {
                "id": 2,
                "name": "TCS",
                "symbol": "TCS",
                "exchange": "NSE",
                "sector": "Information Technology",
                "created_at": "2026-12-16 10:00:00",
            },
        ],
    )
    client = MarketMosaicApiClient(session=session)

    result = client.list_companies()

    assert result.ok is True
    assert result.data is not None
    assert len(result.data) == 2
    assert isinstance(result.data[0], CompanyRecord)
    assert result.data[0].symbol == "HDFCBANK"


def test_list_companies_handles_unexpected_json_type() -> None:
    session = MagicMock(spec=requests.Session)
    session.request.return_value = _mock_response(200, {"unexpected": "dict"})
    client = MarketMosaicApiClient(session=session)

    result = client.list_companies()

    assert result.ok is False
    assert "Expected a list of companies" in (result.error or "")


def test_http_error_extracts_fastapi_detail() -> None:
    session = MagicMock(spec=requests.Session)
    session.request.return_value = _mock_response(
        404, {"detail": "Company with id 99 was not found."}
    )
    client = MarketMosaicApiClient(session=session)

    result = client.get_company(99)

    assert result.ok is False
    assert result.status_code == 404
    assert result.error == "Company with id 99 was not found."


def test_import_market_data_csv_posts_multipart() -> None:
    session = MagicMock(spec=requests.Session)
    session.request.return_value = _mock_response(
        200,
        {
            "inserted_count": 5,
            "skipped_count": 1,
            "rejected_count": 0,
            "rejected_rows": [],
        },
    )
    client = MarketMosaicApiClient(session=session)

    result = client.import_market_data_csv(
        filename="sample.csv",
        file_bytes=b"symbol,recorded_at,open,high,low,close,volume\n",
        data_source="nse_csv",
        data_type="historical",
    )

    assert result.ok is True
    assert result.data is not None
    assert result.data["inserted_count"] == 5


def test_invalid_json_response_returns_predictable_failure() -> None:
    session = MagicMock(spec=requests.Session)
    session.request.return_value = _mock_response(200, json_error=True)
    client = MarketMosaicApiClient(session=session)

    result = client.list_companies()

    assert result.ok is False
    assert result.status_code == 200
    assert "invalid JSON" in (result.error or "")


def test_list_companies_handles_empty_list() -> None:
    session = MagicMock(spec=requests.Session)
    session.request.return_value = _mock_response(200, [])
    client = MarketMosaicApiClient(session=session)

    result = client.list_companies()

    assert result.ok is True
    assert result.data == []


def test_import_market_data_csv_http_error_extracts_detail() -> None:
    session = MagicMock(spec=requests.Session)
    session.request.return_value = _mock_response(
        400, {"detail": "Invalid file type. Only .csv files are supported."}
    )
    client = MarketMosaicApiClient(session=session)

    result = client.import_market_data_csv(
        filename="bad.txt",
        file_bytes=b"abc",
        data_source="nse_csv",
        data_type="historical",
    )

    assert result.ok is False
    assert result.status_code == 400
    assert "Only .csv files are supported" in (result.error or "")


def test_list_news_parses_paginated_payload_and_query_params() -> None:
    session = MagicMock(spec=requests.Session)
    session.request.return_value = _mock_response(
        200,
        {
            "total": 1,
            "limit": 10,
            "offset": 0,
            "items": [
                {
                    "id": 7,
                    "company_id": 1,
                    "company_name": "HDFC Bank",
                    "company_symbol": "HDFCBANK",
                    "headline": "HDFC Bank reports steady deposit growth",
                    "publisher": "Mint",
                    "content": "Quarterly deposit update.",
                    "article_url": "https://example.com/hdfc-deposit",
                    "published_at": "2026-12-17T06:00:00Z",
                    "collected_at": "2026-12-17T10:00:00Z",
                }
            ],
        },
    )
    client = MarketMosaicApiClient(session=session)

    result = client.list_news(symbol="hdfcbank", q="deposit", limit=10, offset=0)

    assert result.ok is True
    assert result.data is not None
    assert result.data.total == 1
    assert len(result.data.items) == 1
    assert result.data.items[0].company_symbol == "HDFCBANK"
    assert result.data.items[0].publisher == "Mint"
    _, kwargs = session.request.call_args
    assert kwargs["params"] == {
        "limit": 10,
        "offset": 0,
        "symbol": "HDFCBANK",
        "q": "deposit",
    }


def test_list_news_handles_api_error() -> None:
    session = MagicMock(spec=requests.Session)
    session.request.return_value = _mock_response(
        500, {"detail": "Failed to retrieve news articles from the database."}
    )
    client = MarketMosaicApiClient(session=session)

    result = client.list_news()

    assert result.ok is False
    assert result.status_code == 500
    assert "Failed to retrieve news articles" in (result.error or "")


def test_ingest_news_parses_summary_payload() -> None:
    session = MagicMock(spec=requests.Session)
    session.request.return_value = _mock_response(
        200,
        {
            "total_fetched": 4,
            "total_valid": 4,
            "total_rejected": 0,
            "total_inserted": 3,
            "total_duplicates_skipped": 1,
            "total_failed": 0,
            "companies_queried": 1,
            "companies_succeeded": 1,
            "companies_failed": 0,
            "collected_at": "2026-12-17T10:00:00Z",
            "company_results": [],
        },
    )
    client = MarketMosaicApiClient(session=session)

    result = client.ingest_news(symbol="TCS", max_articles_per_company=5)

    assert result.ok is True
    assert result.data is not None
    assert result.data.total_inserted == 3
    assert result.data.total_duplicates_skipped == 1

