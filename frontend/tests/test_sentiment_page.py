"""Unit and Streamlit AppTest integration tests for the Sentiment Analysis page."""

from __future__ import annotations

from pathlib import Path
import sys
from unittest.mock import MagicMock, patch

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
    SentimentHistoryResponse,
    SentimentListResponse,
    SentimentRecord,
    SentimentResultRecord,
)
from components.charts import (  # noqa: E402
    build_sentiment_distribution_chart,
    build_sentiment_trend_chart,
)
from config import COLORS, REFERENCE_COMPANIES  # noqa: E402
from pages.sentiment import (  # noqa: E402
    compute_sentiment_summary,
    fetch_all_news_articles,
    fetch_all_sentiment_results,
    latest_results_per_article,
)


def _sentiment_record(
    *,
    rec_id: int,
    article_id: int,
    positive: float,
    negative: float,
    neutral: float,
    label: str,
    analysed_at: str,
    symbol: str = "TCS",
    headline: str = "Sample headline",
) -> SentimentRecord:
    return SentimentRecord(
        id=rec_id,
        article_id=article_id,
        positive_score=positive,
        negative_score=negative,
        neutral_score=neutral,
        predicted_sentiment=label,
        model_name="ProsusAI/finbert",
        analysed_at=analysed_at,
        headline=headline,
        company_id=3,
        company_symbol=symbol,
        company_name=symbol,
    )


def test_latest_results_per_article_uses_timestamp_and_id_tiebreaker() -> None:
    older = _sentiment_record(
        rec_id=1,
        article_id=10,
        positive=0.7,
        negative=0.1,
        neutral=0.2,
        label="positive",
        analysed_at="2026-12-18 10:00:00",
    )
    same_ts_higher_id = _sentiment_record(
        rec_id=5,
        article_id=10,
        positive=0.1,
        negative=0.8,
        neutral=0.1,
        label="negative",
        analysed_at="2026-12-18 10:00:00",
    )
    other_article = _sentiment_record(
        rec_id=2,
        article_id=20,
        positive=0.2,
        negative=0.2,
        neutral=0.6,
        label="neutral",
        analysed_at="2026-12-17 09:00:00",
    )

    latest = latest_results_per_article([older, other_article, same_ts_higher_id])

    assert [r.id for r in latest] == [5, 2]


def test_compute_sentiment_summary_kpis_distribution_and_trend() -> None:
    records = [
        # Repeated analysis for article 10; only id=2 should count
        _sentiment_record(
            rec_id=1,
            article_id=10,
            positive=0.9,
            negative=0.05,
            neutral=0.05,
            label="positive",
            analysed_at="2026-12-17 08:00:00",
        ),
        _sentiment_record(
            rec_id=2,
            article_id=10,
            positive=0.8,
            negative=0.1,
            neutral=0.1,
            label="positive",
            analysed_at="2026-12-18 09:00:00",
        ),
        _sentiment_record(
            rec_id=3,
            article_id=20,
            positive=0.2,
            negative=0.6,
            neutral=0.2,
            label="negative",
            analysed_at="2026-12-18 11:00:00",
        ),
        _sentiment_record(
            rec_id=4,
            article_id=30,
            positive=0.2,
            negative=0.1,
            neutral=0.7,
            label="neutral",
            analysed_at="2026-12-17 12:00:00",
        ),
    ]

    summary = compute_sentiment_summary(records)

    assert summary["distinct_articles"] == 3
    assert abs(summary["mean_positive"] - ((0.8 + 0.2 + 0.2) / 3)) < 1e-9
    assert abs(summary["mean_neutral"] - ((0.1 + 0.2 + 0.7) / 3)) < 1e-9
    assert abs(summary["mean_negative"] - ((0.1 + 0.6 + 0.1) / 3)) < 1e-9
    assert summary["distribution"] == {"positive": 1, "neutral": 1, "negative": 1}

    # Trend dates sorted ascending:
    # 2026-12-17: article 30 -> 0.2 - 0.1 = +0.1
    # 2026-12-18: mean((0.8 - 0.1), (0.2 - 0.6)) = mean(0.7, -0.4) = +0.15
    assert summary["trend_dates"] == ["2026-12-17", "2026-12-18"]
    assert abs(summary["trend_polarities"][0] - 0.1) < 1e-9
    assert abs(summary["trend_polarities"][1] - 0.15) < 1e-9


def test_fetch_all_sentiment_results_paginates_across_multiple_pages() -> None:
    all_records = [
        _sentiment_record(
            rec_id=i,
            article_id=i,
            positive=0.7,
            negative=0.1,
            neutral=0.2,
            label="positive",
            analysed_at="2026-12-18 10:00:00",
        )
        for i in range(1, 6)
    ]

    mock_client = MagicMock(spec=MarketMosaicApiClient)

    def fake_list(symbol=None, limit=50, offset=0):
        chunk = all_records[offset : offset + limit]
        return ApiResult(
            ok=True,
            data=SentimentListResponse(
                total=len(all_records),
                limit=limit,
                offset=offset,
                items=chunk,
            ),
        )

    mock_client.list_sentiment_results.side_effect = fake_list

    records, err = fetch_all_sentiment_results(mock_client, symbol="TCS", page_size=2)

    assert err is None
    assert [r.id for r in records] == [1, 2, 3, 4, 5]
    assert mock_client.list_sentiment_results.call_count == 3


def test_fetch_all_news_articles_paginates_beyond_100_records() -> None:
    all_articles = [
        NewsArticleRecord(
            id=i,
            company_id=3,
            company_name="TCS",
            company_symbol="TCS",
            headline=f"Headline {i}",
            publisher="Mint",
            content="Body",
            article_url=f"https://example.com/tcs-{i}",
            published_at="2026-12-18T06:00:00Z",
            collected_at="2026-12-18T08:00:00Z",
        )
        for i in range(1, 126)
    ]

    mock_client = MagicMock(spec=MarketMosaicApiClient)

    def fake_list_news(symbol=None, q=None, publisher=None, limit=20, offset=0):
        chunk = all_articles[offset : offset + limit]
        return ApiResult(
            ok=True,
            data=NewsListResponse(
                total=len(all_articles),
                limit=limit,
                offset=offset,
                items=chunk,
            ),
        )

    mock_client.list_news.side_effect = fake_list_news

    articles, err = fetch_all_news_articles(mock_client, symbol="TCS", page_size=100)

    assert err is None
    assert len(articles) == 125
    assert articles[0].id == 1
    assert articles[-1].id == 125
    assert mock_client.list_news.call_count == 2


def test_reruns_without_button_click_do_not_trigger_inference() -> None:
    app_path = str(FRONTEND_DIR / "app.py")
    live_companies = [CompanyRecord.from_dict(item) for item in REFERENCE_COMPANIES]
    sample_article = NewsArticleRecord(
        id=1,
        company_id=3,
        company_name="TCS",
        company_symbol="TCS",
        headline="TCS quarterly update",
        publisher="Mint",
        content="Details.",
        article_url="https://example.com/tcs",
        published_at="2026-12-18T06:00:00Z",
        collected_at="2026-12-18T08:00:00Z",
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
                data=NewsListResponse(total=1, limit=100, offset=0, items=[sample_article]),
            ),
        ),
        patch.object(MarketMosaicApiClient, "analyse_article") as mock_analyse,
        patch.object(
            MarketMosaicApiClient,
            "get_sentiment_history",
            return_value=ApiResult(
                ok=True, data=SentimentHistoryResponse(article_id=1, total=0, items=[])
            ),
        ),
        patch.object(
            MarketMosaicApiClient,
            "list_sentiment_results",
            return_value=ApiResult(
                ok=True, data=SentimentListResponse(total=0, limit=100, offset=0, items=[])
            ),
        ),
    ):
        at = AppTest.from_file(app_path, default_timeout=15)
        at.run()
        at.sidebar.button(key="nav_btn_sentiment").click().run()
        assert not at.exception
        # Trigger another rerun by changing company scope
        at.selectbox(key="sentiment_company_scope").select("TCS — TCS").run()
        assert not at.exception
        mock_analyse.assert_not_called()


def test_data_driven_sentiment_charts_and_empty_states() -> None:
    empty_dist = build_sentiment_distribution_chart(
        "All Tracked Companies", {"positive": 0, "neutral": 0, "negative": 0}
    )
    empty_trend = build_sentiment_trend_chart("All Tracked Companies", [], [])

    for fig in (empty_dist, empty_trend):
        assert isinstance(fig, go.Figure)
        assert fig.layout.paper_bgcolor == COLORS["soft_ivory"]
        assert len(fig.layout.annotations) == 1

    assert list(empty_dist.data[0].y) == [0, 0, 0]
    assert len(empty_trend.data[0].x) == 0

    pop_dist = build_sentiment_distribution_chart(
        "TCS", {"positive": 3, "neutral": 1, "negative": 2}
    )
    pop_trend = build_sentiment_trend_chart(
        "TCS", ["2026-12-17", "2026-12-18"], [0.2, 0.5]
    )
    assert list(pop_dist.data[0].y) == [3, 1, 2]
    assert len(pop_dist.layout.annotations) == 0
    assert list(pop_trend.data[0].x) == ["2026-12-17", "2026-12-18"]
    assert list(pop_trend.data[0].y) == [0.2, 0.5]
    assert "Analysis-Date Sentiment Trend" in pop_trend.layout.title.text


def test_sentiment_page_end_to_end_workflow_with_mocked_api() -> None:
    app_path = str(FRONTEND_DIR / "app.py")
    live_companies = [CompanyRecord.from_dict(item) for item in REFERENCE_COMPANIES]
    articles = [
        NewsArticleRecord(
            id=1,
            company_id=3,
            company_name="TCS",
            company_symbol="TCS",
            headline="TCS wins European banking cloud contract",
            publisher="Mint",
            content="Multi-year deal.",
            article_url="https://example.com/tcs-1",
            published_at="2026-12-18T06:00:00Z",
            collected_at="2026-12-18T08:00:00Z",
        ),
        NewsArticleRecord(
            id=2,
            company_id=1,
            company_name="HDFC Bank",
            company_symbol="HDFCBANK",
            headline="HDFC Bank deposit growth accelerates",
            publisher="Economic Times",
            content="Steady Q3 deposits.",
            article_url="https://example.com/hdfc-2",
            published_at="2026-12-18T07:00:00Z",
            collected_at="2026-12-18T08:00:00Z",
        ),
    ]
    stored_sentiment: list[SentimentRecord] = []

    def fake_list_news(symbol=None, q=None, publisher=None, limit=20, offset=0):
        filtered = [a for a in articles if not symbol or a.company_symbol == symbol]
        return ApiResult(
            ok=True,
            data=NewsListResponse(
                total=len(filtered), limit=limit, offset=offset, items=filtered
            ),
        )

    def fake_analyse(article_id: int):
        art = next(a for a in articles if a.id == article_id)
        new_id = len(stored_sentiment) + 1
        rec = _sentiment_record(
            rec_id=new_id,
            article_id=article_id,
            positive=0.85,
            negative=0.05,
            neutral=0.10,
            label="positive",
            analysed_at="2026-12-18 12:00:00",
            symbol=art.company_symbol or "TCS",
            headline=art.headline,
        )
        stored_sentiment.append(rec)
        return ApiResult(
            ok=True,
            data=SentimentResultRecord(
                id=rec.id,
                article_id=rec.article_id,
                positive_score=rec.positive_score,
                negative_score=rec.negative_score,
                neutral_score=rec.neutral_score,
                predicted_sentiment=rec.predicted_sentiment,
                model_name=rec.model_name,
                analysed_at=rec.analysed_at,
            ),
        )

    def fake_history(article_id: int):
        items = [
            SentimentResultRecord(
                id=r.id,
                article_id=r.article_id,
                positive_score=r.positive_score,
                negative_score=r.negative_score,
                neutral_score=r.neutral_score,
                predicted_sentiment=r.predicted_sentiment,
                model_name=r.model_name,
                analysed_at=r.analysed_at,
            )
            for r in reversed(stored_sentiment)
            if r.article_id == article_id
        ]
        return ApiResult(
            ok=True,
            data=SentimentHistoryResponse(
                article_id=article_id, total=len(items), items=items
            ),
        )

    def fake_list_sentiment(symbol=None, limit=50, offset=0):
        filtered = [r for r in stored_sentiment if not symbol or r.company_symbol == symbol]
        return ApiResult(
            ok=True,
            data=SentimentListResponse(
                total=len(filtered),
                limit=limit,
                offset=offset,
                items=filtered[offset : offset + limit],
            ),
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
        patch.object(MarketMosaicApiClient, "list_news", side_effect=fake_list_news),
        patch.object(MarketMosaicApiClient, "analyse_article", side_effect=fake_analyse),
        patch.object(
            MarketMosaicApiClient, "get_sentiment_history", side_effect=fake_history
        ),
        patch.object(
            MarketMosaicApiClient,
            "list_sentiment_results",
            side_effect=fake_list_sentiment,
        ),
    ):
        at = AppTest.from_file(app_path, default_timeout=15)
        at.run()
        at.sidebar.button(key="nav_btn_sentiment").click().run()
        assert not at.exception

        # Trigger analysis on selected article
        at.button(key="sentiment_analyse_btn").click().run()
        assert not at.exception
        assert len(stored_sentiment) == 1
        success_msgs = "\n".join(s.value for s in at.success)
        assert "POSITIVE" in success_msgs

        # Filter by HDFCBANK (which has not been analysed yet)
        at.selectbox(key="sentiment_company_scope").select("HDFCBANK — HDFC Bank").run()
        assert not at.exception
        md_text = "\n".join(m.value for m in at.markdown)
        assert "No Sentiment Results Stored Yet" in md_text


def test_sentiment_page_empty_news_analysis_error_and_offline_states() -> None:
    app_path = str(FRONTEND_DIR / "app.py")
    live_companies = [CompanyRecord.from_dict(item) for item in REFERENCE_COMPANIES]

    # 1. Empty news repository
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
                ok=True, data=NewsListResponse(total=0, limit=100, offset=0, items=[])
            ),
        ),
        patch.object(
            MarketMosaicApiClient,
            "list_sentiment_results",
            return_value=ApiResult(
                ok=True, data=SentimentListResponse(total=0, limit=100, offset=0, items=[])
            ),
        ),
    ):
        at_empty = AppTest.from_file(app_path, default_timeout=15)
        at_empty.run()
        at_empty.sidebar.button(key="nav_btn_sentiment").click().run()
        assert not at_empty.exception
        assert "No Persisted News Articles Found" in "\n".join(
            m.value for m in at_empty.markdown
        )

    # 2. Analysis failure (503) & list_sentiment_results failure (500)
    sample_article = NewsArticleRecord(
        id=1,
        company_id=3,
        company_name="TCS",
        company_symbol="TCS",
        headline="TCS quarterly update",
        publisher="Mint",
        content="Details.",
        article_url="https://example.com/tcs",
        published_at="2026-12-18T06:00:00Z",
        collected_at="2026-12-18T08:00:00Z",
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
                data=NewsListResponse(total=1, limit=100, offset=0, items=[sample_article]),
            ),
        ),
        patch.object(
            MarketMosaicApiClient,
            "analyse_article",
            return_value=ApiResult(
                ok=False, status_code=503, error="Model unavailable"
            ),
        ),
        patch.object(
            MarketMosaicApiClient,
            "get_sentiment_history",
            return_value=ApiResult(
                ok=True, data=SentimentHistoryResponse(article_id=1, total=0, items=[])
            ),
        ),
        patch.object(
            MarketMosaicApiClient,
            "list_sentiment_results",
            return_value=ApiResult(
                ok=False, status_code=500, error="Database query failed"
            ),
        ),
    ):
        at_err = AppTest.from_file(app_path, default_timeout=15)
        at_err.run()
        at_err.sidebar.button(key="nav_btn_sentiment").click().run()
        at_err.button(key="sentiment_analyse_btn").click().run()
        assert not at_err.exception
        assert "Model unavailable" in "\n".join(e.value for e in at_err.error)
        assert "Unable to Retrieve Stored Sentiment Results" in "\n".join(
            m.value for m in at_err.markdown
        )

    # 3. Backend offline
    with (
        patch.object(
            MarketMosaicApiClient,
            "check_health",
            return_value=ApiResult(
                ok=False, error="Connection refused", is_connection_error=True
            ),
        ),
        patch.object(
            MarketMosaicApiClient,
            "list_companies",
            return_value=ApiResult(
                ok=False, error="Connection refused", is_connection_error=True
            ),
        ),
    ):
        at_off = AppTest.from_file(app_path, default_timeout=15)
        at_off.run()
        at_off.sidebar.button(key="nav_btn_sentiment").click().run()
        assert not at_off.exception
        assert "FastAPI Backend Is Currently Unreachable" in "\n".join(
            m.value for m in at_off.markdown
        )
