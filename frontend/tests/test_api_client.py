"""Unit tests for the MarketMosaic FastAPI HTTP client."""

from __future__ import annotations

from pathlib import Path
import sys
from unittest.mock import MagicMock

import requests

FRONTEND_DIR = Path(__file__).resolve().parents[1]
if str(FRONTEND_DIR) not in sys.path:
    sys.path.insert(0, str(FRONTEND_DIR))

from api.client import (  # noqa: E402
    DEFAULT_SENTIMENT_ANALYSIS_TIMEOUT_SECONDS,
    CompanyRecord,
    MarketMosaicApiClient,
    RiskAssessmentRecord,
    RiskHistoryResponse,
    RiskListResponse,
    SentimentHistoryResponse,
    SentimentListResponse,
    SentimentRecord,
    SentimentResultRecord,
)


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
    from api.client import DEFAULT_NEWS_INGEST_TIMEOUT_SECONDS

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
    _, kwargs = session.request.call_args
    assert kwargs["timeout"] == DEFAULT_NEWS_INGEST_TIMEOUT_SECONDS


def test_ingest_news_respects_custom_timeout_and_handles_timeout_error() -> None:
    session = MagicMock(spec=requests.Session)
    session.request.side_effect = requests.Timeout("timed out")
    client = MarketMosaicApiClient(session=session)

    result = client.ingest_news(symbol="TCS", timeout=25.0)

    assert result.ok is False
    assert result.is_connection_error is True
    assert "25.0s" in (result.error or "")
    _, kwargs = session.request.call_args
    assert kwargs["timeout"] == 25.0


def test_analyse_article_parses_result_and_posts_correct_path() -> None:
    session = MagicMock(spec=requests.Session)
    session.request.return_value = _mock_response(
        200,
        {
            "id": 11,
            "article_id": 7,
            "positive_score": 0.84,
            "negative_score": 0.05,
            "neutral_score": 0.11,
            "predicted_sentiment": "positive",
            "model_name": "ProsusAI/finbert",
            "analysed_at": "2026-12-18 12:00:00",
        },
    )
    client = MarketMosaicApiClient(base_url="http://127.0.0.1:8000", session=session)

    result = client.analyse_article(7)

    assert result.ok is True
    assert result.status_code == 200
    assert isinstance(result.data, SentimentResultRecord)
    assert result.data.id == 11
    assert result.data.article_id == 7
    assert result.data.predicted_sentiment == "positive"
    _, kwargs = session.request.call_args
    assert kwargs["method"] == "POST"
    assert kwargs["url"] == "http://127.0.0.1:8000/api/sentiment/analyse/7"
    assert kwargs["timeout"] == DEFAULT_SENTIMENT_ANALYSIS_TIMEOUT_SECONDS


def test_analyse_article_handles_timeout_and_custom_timeout() -> None:
    session = MagicMock(spec=requests.Session)
    session.request.side_effect = requests.Timeout("timed out")
    client = MarketMosaicApiClient(base_url="http://127.0.0.1:8000", session=session)

    result = client.analyse_article(7)
    assert result.ok is False
    assert result.is_connection_error is True
    assert "120.0s" in (result.error or "")
    _, kwargs = session.request.call_args
    assert kwargs["timeout"] == 120.0

    custom_res = client.analyse_article(7, timeout=90.0)
    assert custom_res.ok is False
    assert custom_res.is_connection_error is True
    assert "90.0s" in (custom_res.error or "")
    _, kwargs = session.request.call_args
    assert kwargs["timeout"] == 90.0


def test_analyse_article_handles_backend_error_and_malformed_payload() -> None:
    session = MagicMock(spec=requests.Session)
    session.request.return_value = _mock_response(
        503, {"detail": "Sentiment analysis model is currently unavailable."}
    )
    client = MarketMosaicApiClient(session=session)

    err_res = client.analyse_article(7)
    assert err_res.ok is False
    assert err_res.status_code == 503
    assert "unavailable" in (err_res.error or "")

    session.request.return_value = _mock_response(200, {"id": 11})  # missing fields
    bad_res = client.analyse_article(7)
    assert bad_res.ok is False
    assert bad_res.status_code == 200
    assert "Malformed sentiment analysis payload" in (bad_res.error or "")


def test_get_sentiment_history_parses_records_and_handles_errors() -> None:
    session = MagicMock(spec=requests.Session)
    session.request.return_value = _mock_response(
        200,
        {
            "article_id": 7,
            "total": 1,
            "items": [
                {
                    "id": 11,
                    "article_id": 7,
                    "positive_score": 0.84,
                    "negative_score": 0.05,
                    "neutral_score": 0.11,
                    "predicted_sentiment": "positive",
                    "model_name": "ProsusAI/finbert",
                    "analysed_at": "2026-12-18 12:00:00",
                }
            ],
        },
    )
    client = MarketMosaicApiClient(base_url="http://127.0.0.1:8000", session=session)

    result = client.get_sentiment_history(7)

    assert result.ok is True
    assert isinstance(result.data, SentimentHistoryResponse)
    assert result.data.article_id == 7
    assert result.data.total == 1
    assert len(result.data.items) == 1
    assert isinstance(result.data.items[0], SentimentResultRecord)
    _, kwargs = session.request.call_args
    assert kwargs["method"] == "GET"
    assert kwargs["url"] == "http://127.0.0.1:8000/api/sentiment/article/7/history"

    # Malformed items type
    session.request.return_value = _mock_response(200, {"article_id": 7, "total": 1, "items": "bad"})
    malformed = client.get_sentiment_history(7)
    assert malformed.ok is False
    assert "Malformed sentiment history payload" in (malformed.error or "")

    # Connection error preservation
    session.request.side_effect = requests.ConnectionError("refused")
    conn_err = client.get_sentiment_history(7)
    assert conn_err.ok is False
    assert conn_err.is_connection_error is True


def test_list_sentiment_results_parses_payload_and_query_params() -> None:
    session = MagicMock(spec=requests.Session)
    session.request.return_value = _mock_response(
        200,
        {
            "total": 1,
            "limit": 25,
            "offset": 5,
            "items": [
                {
                    "id": 11,
                    "article_id": 7,
                    "positive_score": 0.84,
                    "negative_score": 0.05,
                    "neutral_score": 0.11,
                    "predicted_sentiment": "positive",
                    "model_name": "ProsusAI/finbert",
                    "analysed_at": "2026-12-18 12:00:00",
                    "headline": "TCS wins banking deal",
                    "company_id": 3,
                    "company_symbol": "TCS",
                    "company_name": "TCS",
                }
            ],
        },
    )
    client = MarketMosaicApiClient(base_url="http://127.0.0.1:8000", session=session)

    result = client.list_sentiment_results(symbol=" tcs ", limit=25, offset=5)

    assert result.ok is True
    assert isinstance(result.data, SentimentListResponse)
    assert result.data.total == 1
    assert result.data.limit == 25
    assert result.data.offset == 5
    assert isinstance(result.data.items[0], SentimentRecord)
    assert result.data.items[0].headline == "TCS wins banking deal"
    assert result.data.items[0].company_symbol == "TCS"
    _, kwargs = session.request.call_args
    assert kwargs["method"] == "GET"
    assert kwargs["url"] == "http://127.0.0.1:8000/api/sentiment"
    assert kwargs["params"] == {"limit": 25, "offset": 5, "symbol": "TCS"}


def test_list_sentiment_results_handles_malformed_and_http_errors() -> None:
    session = MagicMock(spec=requests.Session)
    session.request.return_value = _mock_response(200, ["not", "a", "dict"])
    client = MarketMosaicApiClient(session=session)

    non_dict = client.list_sentiment_results()
    assert non_dict.ok is False
    assert "Expected a JSON object" in (non_dict.error or "")

    session.request.return_value = _mock_response(
        400, {"detail": "Query parameter 'symbol' must not be blank when provided."}
    )
    http_err = client.list_sentiment_results()
    assert http_err.ok is False
    assert http_err.status_code == 400
    assert "must not be blank" in (http_err.error or "")


def _sample_risk_payload(
    *,
    assessment_id: int = 1,
    article_id: int = 7,
    risk_score: float | None = 22.5,
    risk_level: str = "Low",
    include_article_meta: bool = False,
) -> dict:
    payload: dict = {
        "id": assessment_id,
        "article_id": article_id,
        "risk_score": risk_score,
        "risk_level": risk_level,
        "coverage_ratio": 0.65,
        "min_coverage_threshold": 0.40,
        "is_sufficient_coverage": risk_level != "Insufficient Data",
        "indicators_evaluated": 2 if risk_score is not None else 0,
        "indicators_unavailable": 3 if risk_score is not None else 5,
        "evaluated_indicator_names": (
            ["extreme_sentiment", "source_metadata_completeness"]
            if risk_score is not None
            else []
        ),
        "risk_factors": [
            {
                "name": "extreme_sentiment",
                "label": "Extreme Sentiment Polarity",
                "status": "normal" if risk_score is not None else "unavailable",
                "score": 18.0 if risk_score is not None else None,
                "weight": 0.25,
                "effective_weight": 0.5556 if risk_score is not None else 0.0,
                "weighted_contribution": 10.0 if risk_score is not None else None,
                "evidence": {"raw_extremity": 0.47},
                "reason": "Normal tone.",
                "unavailable_reason": None if risk_score is not None else "Missing sentiment",
            }
        ],
        "explanation": "Evaluated indicators.",
        "methodology_note": "Heuristic design choice.",
        "assessed_at": "2026-12-19 10:00:00",
    }
    if include_article_meta:
        payload.update(
            {
                "headline": "HDFC Bank steady Q3 update",
                "article_url": "https://example.com/hdfc",
                "publisher": "Mint",
                "published_at": "2026-12-19T06:00:00Z",
                "company_id": 1,
                "company_symbol": "HDFCBANK",
                "company_name": "HDFC Bank",
            }
        )
    return payload


def test_analyse_article_risk_parses_result_and_preserves_null_score() -> None:
    session = MagicMock(spec=requests.Session)
    session.request.return_value = _mock_response(
        200,
        _sample_risk_payload(
            assessment_id=14,
            article_id=7,
            risk_score=None,
            risk_level="Insufficient Data",
        ),
    )
    client = MarketMosaicApiClient(base_url="http://127.0.0.1:8000", session=session)

    result = client.analyse_article_risk(7)

    assert result.ok is True
    assert isinstance(result.data, RiskAssessmentRecord)
    assert result.data.id == 14
    assert result.data.risk_score is None
    assert result.data.risk_level == "Insufficient Data"
    assert result.data.risk_factors[0].score is None
    assert result.data.risk_factors[0].weighted_contribution is None
    _, kwargs = session.request.call_args
    assert kwargs["method"] == "POST"
    assert kwargs["url"] == "http://127.0.0.1:8000/api/risk/analyse/7"


def test_analyse_article_risk_handles_timeout_and_http_errors() -> None:
    session = MagicMock(spec=requests.Session)
    session.request.side_effect = requests.Timeout("timed out")
    client = MarketMosaicApiClient(session=session)

    timeout_res = client.analyse_article_risk(7)
    assert timeout_res.ok is False
    assert timeout_res.is_connection_error is True

    session.request.side_effect = None
    session.request.return_value = _mock_response(
        404, {"detail": "News article with id 7 was not found."}
    )
    not_found = client.analyse_article_risk(7)
    assert not_found.ok is False
    assert not_found.status_code == 404
    assert "not found" in (not_found.error or "")


def test_get_article_risk_history_parses_records_and_malformed_payload() -> None:
    session = MagicMock(spec=requests.Session)
    session.request.return_value = _mock_response(
        200,
        {
            "article_id": 7,
            "total": 1,
            "items": [_sample_risk_payload(assessment_id=3, article_id=7, risk_score=31.5, risk_level="Moderate")],
        },
    )
    client = MarketMosaicApiClient(base_url="http://127.0.0.1:8000", session=session)

    res = client.get_article_risk_history(7)
    assert res.ok is True
    assert isinstance(res.data, RiskHistoryResponse)
    assert res.data.total == 1
    assert res.data.items[0].risk_score == 31.5
    _, kwargs = session.request.call_args
    assert kwargs["url"] == "http://127.0.0.1:8000/api/risk/article/7"

    session.request.return_value = _mock_response(200, {"article_id": 7, "total": 1, "items": "invalid"})
    bad = client.get_article_risk_history(7)
    assert bad.ok is False
    assert "Malformed risk history payload" in (bad.error or "")


def test_list_risk_assessments_passes_filters_and_preserves_null_scores() -> None:
    session = MagicMock(spec=requests.Session)
    session.request.return_value = _mock_response(
        200,
        {
            "total": 1,
            "limit": 10,
            "offset": 20,
            "items": [
                _sample_risk_payload(
                    assessment_id=9,
                    article_id=7,
                    risk_score=None,
                    risk_level="Insufficient Data",
                    include_article_meta=True,
                )
            ],
        },
    )
    client = MarketMosaicApiClient(base_url="http://127.0.0.1:8000", session=session)

    res = client.list_risk_assessments(
        symbol=" hdfcbank ",
        risk_level="Insufficient Data",
        min_score=0.0,
        max_score=80.0,
        q="deposit",
        limit=10,
        offset=20,
    )

    assert res.ok is True
    assert isinstance(res.data, RiskListResponse)
    assert res.data.total == 1
    assert res.data.items[0].risk_score is None
    assert res.data.items[0].company_symbol == "HDFCBANK"
    _, kwargs = session.request.call_args
    assert kwargs["method"] == "GET"
    assert kwargs["url"] == "http://127.0.0.1:8000/api/risk"
    assert kwargs["params"] == {
        "limit": 10,
        "offset": 20,
        "symbol": "HDFCBANK",
        "risk_level": "Insufficient Data",
        "min_score": 0.0,
        "max_score": 80.0,
        "q": "deposit",
    }
