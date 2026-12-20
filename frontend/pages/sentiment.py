"""Page 4 — Financial News Sentiment Analysis."""

from __future__ import annotations

from collections import defaultdict
from typing import TYPE_CHECKING, Any

import streamlit as st

from api.client import MarketMosaicApiClient, NewsArticleRecord, SentimentRecord
from components.cards import render_empty_state, render_kpi_row
from components.charts import (
    build_sentiment_distribution_chart,
    build_sentiment_trend_chart,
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

SENTIMENT_PAGE_SIZE = 100
NEWS_PAGE_SIZE = 100
MAX_PAGINATION_PAGES = 100


def fetch_all_news_articles(
    client: MarketMosaicApiClient,
    symbol: str | None = None,
    page_size: int = NEWS_PAGE_SIZE,
    max_pages: int = MAX_PAGINATION_PAGES,
) -> tuple[list[NewsArticleRecord], str | None]:
    """Retrieve all paginated news articles for the selected scope safely."""
    collected: list[NewsArticleRecord] = []
    offset = 0
    for _ in range(max_pages):
        res = client.list_news(
            symbol=symbol,
            limit=page_size,
            offset=offset,
        )
        if not res.ok or res.data is None:
            return [], res.error or "Failed to retrieve persisted news articles."
        page_items = res.data.items
        if not page_items:
            break
        collected.extend(page_items)
        offset += len(page_items)
        if len(collected) >= res.data.total or len(page_items) < page_size:
            break
    return collected, None


def fetch_all_sentiment_results(
    client: MarketMosaicApiClient,
    symbol: str | None = None,
    page_size: int = SENTIMENT_PAGE_SIZE,
    max_pages: int = MAX_PAGINATION_PAGES,
) -> tuple[list[SentimentRecord], str | None]:
    """Retrieve all paginated sentiment records for the selected scope safely."""
    collected: list[SentimentRecord] = []
    offset = 0
    for _ in range(max_pages):
        res = client.list_sentiment_results(
            symbol=symbol,
            limit=page_size,
            offset=offset,
        )
        if not res.ok or res.data is None:
            return [], res.error or "Unable to retrieve persisted sentiment results."
        page_items = res.data.items
        if not page_items:
            break
        collected.extend(page_items)
        offset += len(page_items)
        if len(collected) >= res.data.total or len(page_items) < page_size:
            break
    return collected, None


def latest_results_per_article(records: list[SentimentRecord]) -> list[SentimentRecord]:
    """Keep only the newest sentiment record per article (analysed_at, id)."""
    latest_by_article: dict[int, SentimentRecord] = {}
    for record in records:
        existing = latest_by_article.get(record.article_id)
        if existing is None or (record.analysed_at, record.id) > (
            existing.analysed_at,
            existing.id,
        ):
            latest_by_article[record.article_id] = record
    return sorted(
        latest_by_article.values(),
        key=lambda r: (r.analysed_at, r.id),
        reverse=True,
    )


def compute_sentiment_summary(records: list[SentimentRecord]) -> dict[str, Any]:
    """Compute distinct article KPIs, class counts, and analysis-date polarity trend."""
    latest = latest_results_per_article(records)
    if not latest:
        return {
            "distinct_articles": 0,
            "mean_positive": None,
            "mean_neutral": None,
            "mean_negative": None,
            "distribution": {"positive": 0, "neutral": 0, "negative": 0},
            "trend_dates": [],
            "trend_polarities": [],
            "latest_records": [],
        }

    count = len(latest)
    mean_positive = sum(r.positive_score for r in latest) / count
    mean_neutral = sum(r.neutral_score for r in latest) / count
    mean_negative = sum(r.negative_score for r in latest) / count

    distribution = {"positive": 0, "neutral": 0, "negative": 0}
    polarity_by_date: dict[str, list[float]] = defaultdict(list)

    for rec in latest:
        label = rec.predicted_sentiment.strip().lower()
        if label in distribution:
            distribution[label] += 1
        date_key = rec.analysed_at[:10] if rec.analysed_at else ""
        if len(date_key) == 10:
            polarity_by_date[date_key].append(rec.positive_score - rec.negative_score)

    trend_dates = sorted(polarity_by_date.keys())
    trend_polarities = [
        sum(polarity_by_date[d]) / len(polarity_by_date[d]) for d in trend_dates
    ]

    return {
        "distinct_articles": count,
        "mean_positive": mean_positive,
        "mean_neutral": mean_neutral,
        "mean_negative": mean_negative,
        "distribution": distribution,
        "trend_dates": trend_dates,
        "trend_polarities": trend_polarities,
        "latest_records": latest,
    }


def _format_article_option(article: NewsArticleRecord) -> str:
    """Format an article record for the Streamlit article selector."""
    publisher = article.publisher or "Unknown Publisher"
    symbol = article.company_symbol or "MARKET"
    return f"[#{article.id} · {symbol}] {article.headline} ({publisher})"


def _render_kpi_summary(summary: dict[str, Any], backend_online: bool) -> None:
    """Render the four aggregate sentiment KPI cards."""
    distinct = int(summary["distinct_articles"])
    if distinct == 0:
        meta_note = "Awaiting scored articles" if backend_online else "Backend offline"
        render_kpi_row(
            [
                {"label": "Positive Sentiment", "value": "—", "meta": meta_note, "pending": True},
                {"label": "Neutral Sentiment", "value": "—", "meta": meta_note, "pending": True},
                {"label": "Negative Sentiment", "value": "—", "meta": meta_note, "pending": True},
                {"label": "Analysed Articles", "value": "0", "meta": meta_note, "pending": True},
            ]
        )
        return

    render_kpi_row(
        [
            {
                "label": "Positive Sentiment",
                "value": f"{summary['mean_positive'] * 100:.1f}%",
                "meta": f"Mean across {distinct} articles",
            },
            {
                "label": "Neutral Sentiment",
                "value": f"{summary['mean_neutral'] * 100:.1f}%",
                "meta": f"Mean across {distinct} articles",
            },
            {
                "label": "Negative Sentiment",
                "value": f"{summary['mean_negative'] * 100:.1f}%",
                "meta": f"Mean across {distinct} articles",
            },
            {
                "label": "Analysed Articles",
                "value": str(distinct),
                "meta": "Distinct scored articles",
            },
        ]
    )


def _render_article_analysis_workbench(
    ctx: FrontendContext,
    selected_symbol: str | None,
) -> None:
    """Render article selection, explicit FinBERT inference button, and history."""
    render_section_header(
        label="ARTICLE INFERENCE WORKBENCH",
        title="Run FinBERT Sentiment Analysis",
        description=(
            "Select a persisted news article and click Analyse with FinBERT to "
            "compute and store a new historical sentiment record."
        ),
    )

    articles, news_error = fetch_all_news_articles(
        ctx.client,
        symbol=selected_symbol,
    )
    if news_error is not None:
        render_empty_state(
            eyebrow="NEWS REPOSITORY UNAVAILABLE",
            title="Unable to Load Articles for Sentiment Analysis",
            body=news_error,
            badge_text="API Error",
        )
        return

    if not articles:
        render_empty_state(
            eyebrow="NO ARTICLES AVAILABLE",
            title="No Persisted News Articles Found",
            body=(
                "No stored articles match the selected company scope. Ingest news "
                "from the News Explorer page before running FinBERT analysis."
            ),
            badge_text="news_articles Empty",
        )
        return

    article_by_label = {_format_article_option(a): a for a in articles}
    selected_label = st.selectbox(
        "Select Persisted Article",
        options=list(article_by_label.keys()),
        key="sentiment_article_select",
    )
    selected_article = article_by_label[selected_label]

    action_col, info_col = st.columns([1.2, 2.8], vertical_alignment="center")
    with action_col:
        run_clicked = st.button(
            "Analyse with FinBERT",
            key="sentiment_analyse_btn",
            type="primary",
        )
    with info_col:
        st.caption(
            f"Article #{selected_article.id} · "
            f"{selected_article.company_symbol or 'UNLINKED'} · "
            f"{selected_article.publisher or 'Unknown Publisher'}"
        )

    if run_clicked:
        with st.spinner("Running FinBERT sentiment inference..."):
            analyse_res = ctx.client.analyse_article(selected_article.id)
        if not analyse_res.ok or analyse_res.data is None:
            st.error(analyse_res.error or "Sentiment analysis request failed.")
        else:
            rec = analyse_res.data
            st.success(
                f"Stored FinBERT analysis #{rec.id}: "
                f"{rec.predicted_sentiment.upper()} "
                f"(Pos {rec.positive_score:.4f}, Neu {rec.neutral_score:.4f}, "
                f"Neg {rec.negative_score:.4f}) · Model: {rec.model_name} · "
                f"Analysed at: {rec.analysed_at}"
            )

    history_res = ctx.client.get_sentiment_history(selected_article.id)
    if not history_res.ok or history_res.data is None:
        st.warning(history_res.error or "Unable to retrieve sentiment history for this article.")
        return

    history_items = history_res.data.items
    if not history_items:
        render_empty_state(
            eyebrow="ARTICLE SENTIMENT HISTORY",
            title="No Analyses Recorded for This Article Yet",
            body=(
                "Click 'Analyse with FinBERT' above to score this article and "
                "record its first historical entry."
            ),
            badge_text=f"Article #{selected_article.id} Unscored",
        )
        return

    st.markdown(f"**Analysis History for Article #{selected_article.id}** ({history_res.data.total} total, newest first)")
    history_rows = [
        {
            "Record ID": item.id,
            "Sentiment": item.predicted_sentiment.upper(),
            "Positive": round(item.positive_score, 4),
            "Neutral": round(item.neutral_score, 4),
            "Negative": round(item.negative_score, 4),
            "Model": item.model_name,
            "Analysed At": item.analysed_at,
        }
        for item in history_items
    ]
    st.dataframe(history_rows, width="stretch", hide_index=True)


def render_sentiment_analysis(ctx: FrontendContext) -> None:
    """Render the FinBERT sentiment research interface."""
    status_label = (
        "FinBERT Engine Ready"
        if ctx.backend_online
        else "Backend Offline · Sentiment Unavailable"
    )
    status_variant = "online" if ctx.backend_online else "offline"

    render_page_header(
        eyebrow="NLP ANALYTICS · FINBERT PIPELINE",
        title="Sentiment Analysis",
        subtitle=(
            "Domain-adapted financial sentiment scoring across tracked NSE companies, "
            "comparing positive, neutral, and negative coverage probabilities."
        ),
        status_label=status_label,
        status_variant=status_variant,
    )

    render_backend_status_banner(
        backend_online=ctx.backend_online,
        error_message=ctx.backend_error,
        api_url=API_BASE_URL,
    )

    company_map = {f"{c.symbol} — {c.name}": c.symbol for c in ctx.companies}
    company_options = ["All Tracked Companies", *company_map.keys()]
    sel_col1, sel_col2 = st.columns([2, 1])
    with sel_col1:
        selected_scope = st.selectbox(
            "Analysis Scope",
            options=company_options,
            key="sentiment_company_scope",
        )
    with sel_col2:
        st.selectbox(
            "Scoring Model",
            options=["ProsusAI/finbert"],
            key="sentiment_model_select",
        )

    selected_symbol = company_map.get(selected_scope)

    if not ctx.backend_online:
        empty_summary = compute_sentiment_summary([])
        render_section_header(
            label="SENTIMENT SUMMARY",
            title="Aggregate Polarity Breakdown",
        )
        _render_kpi_summary(empty_summary, backend_online=False)
        render_empty_state(
            eyebrow="BACKEND OFFLINE",
            title="FastAPI Backend Is Currently Unreachable",
            body=(
                "Start the MarketMosaic FastAPI server to browse persisted articles, "
                "run FinBERT sentiment inference, and view historical scores."
            ),
            badge_text="Offline Mode",
        )
        return

    _render_article_analysis_workbench(ctx, selected_symbol)

    all_records, fetch_error = fetch_all_sentiment_results(
        ctx.client, symbol=selected_symbol
    )
    if fetch_error is not None:
        render_section_header(
            label="SENTIMENT SUMMARY",
            title="Aggregate Polarity Breakdown",
        )
        _render_kpi_summary(compute_sentiment_summary([]), backend_online=True)
        render_empty_state(
            eyebrow="SENTIMENT QUERY ERROR",
            title="Unable to Retrieve Stored Sentiment Results",
            body=fetch_error,
            badge_text="API Error",
        )
        return

    summary = compute_sentiment_summary(all_records)

    render_section_header(
        label="SENTIMENT SUMMARY",
        title="Aggregate Polarity Breakdown",
        description=(
            "Aggregated from the latest FinBERT analysis per distinct persisted article "
            "within the selected scope."
        ),
    )
    _render_kpi_summary(summary, backend_online=True)

    render_section_header(
        label="DISTRIBUTION & TRENDS",
        title="Sentiment Visualisations",
    )
    chart_col1, chart_col2 = st.columns(2, gap="medium")
    with chart_col1:
        dist_fig = build_sentiment_distribution_chart(
            selected_scope, summary["distribution"]
        )
        st.plotly_chart(dist_fig, width="stretch", config={"displayModeBar": False})
    with chart_col2:
        trend_fig = build_sentiment_trend_chart(
            selected_scope,
            summary["trend_dates"],
            summary["trend_polarities"],
        )
        st.plotly_chart(trend_fig, width="stretch", config={"displayModeBar": False})

    render_section_header(
        label="ARTICLE-LEVEL RESULTS",
        title="Stored Sentiment Results",
    )
    if not all_records:
        render_empty_state(
            eyebrow="NO STORED ANALYSES",
            title="No Sentiment Results Stored Yet",
            body=(
                "Select a persisted article above and click 'Analyse with FinBERT' "
                "to populate stored sentiment scores."
            ),
            badge_text="sentiment_results Empty",
        )
    else:
        table_rows = [
            {
                "Headline": rec.headline,
                "Company": rec.company_symbol or "UNLINKED",
                "Sentiment": rec.predicted_sentiment.upper(),
                "Positive": round(rec.positive_score, 4),
                "Negative": round(rec.negative_score, 4),
                "Neutral": round(rec.neutral_score, 4),
                "Model": rec.model_name,
                "Analysed At": rec.analysed_at,
            }
            for rec in all_records
        ]
        st.dataframe(table_rows, width="stretch", hide_index=True)

    render_integrity_notice(
        title="Analytical Integrity Notice",
        body=(
            "FinBERT sentiment scores measure financial tone (positive, neutral, negative) "
            "in news text. They are NOT truthfulness scores or misinformation probabilities."
        ),
    )
