"""Plotly visualization helpers styled to the MarketMosaic editorial palette.

All prepared chart builders intentionally avoid fabricating data points; when
backend time-series or NLP outputs are unavailable, they render cleanly themed
Plotly canvases with explicit status annotations.
"""

from __future__ import annotations

import plotly.graph_objects as go

from config import COLORS


def apply_editorial_plotly_layout(
    fig: go.Figure,
    title: str,
    xaxis_title: str = "",
    yaxis_title: str = "",
    height: int = 340,
) -> go.Figure:
    """Apply Warm Sand / Soft Ivory institutional typography and grid styling."""
    fig.update_layout(
        title={
            "text": title,
            "x": 0.02,
            "xanchor": "left",
            "font": {
                "family": "Cormorant Garamond, Georgia, serif",
                "size": 20,
                "color": COLORS["espresso"],
            },
        },
        height=height,
        margin={"l": 52, "r": 24, "t": 52, "b": 44},
        paper_bgcolor=COLORS["soft_ivory"],
        plot_bgcolor=COLORS["soft_ivory"],
        font={
            "family": "Manrope, Segoe UI, sans-serif",
            "size": 12,
            "color": COLORS["espresso"],
        },
        hovermode="x unified",
        hoverlabel={
            "bgcolor": COLORS["deep_burgundy"],
            "bordercolor": COLORS["antique_gold"],
            "font": {
                "family": "IBM Plex Mono, Consolas, monospace",
                "size": 11,
                "color": COLORS["soft_ivory"],
            },
        },
        xaxis={
            "title": xaxis_title,
            "showgrid": True,
            "gridcolor": COLORS["stone"],
            "gridwidth": 1,
            "linecolor": COLORS["stone"],
            "tickfont": {"family": "IBM Plex Mono, monospace", "size": 11},
            "zeroline": False,
        },
        yaxis={
            "title": yaxis_title,
            "showgrid": True,
            "gridcolor": COLORS["stone"],
            "gridwidth": 1,
            "linecolor": COLORS["stone"],
            "tickfont": {"family": "IBM Plex Mono, monospace", "size": 11},
            "zeroline": False,
        },
    )
    return fig


def _add_pending_annotation(fig: go.Figure, message: str) -> go.Figure:
    """Attach a restrained centered status note to an empty Plotly canvas."""
    fig.add_annotation(
        text=message,
        xref="paper",
        yref="paper",
        x=0.5,
        y=0.5,
        showarrow=False,
        align="center",
        bgcolor=COLORS["warm_sand"],
        bordercolor=COLORS["antique_gold"],
        borderwidth=1,
        borderpad=12,
        font={
            "family": "Manrope, Segoe UI, sans-serif",
            "size": 12,
            "color": COLORS["muted_taupe"],
        },
    )
    fig.update_xaxes(showticklabels=False)
    fig.update_yaxes(showticklabels=False)
    return fig


def build_prepared_price_chart(
    symbol: str,
    start_date: str,
    end_date: str,
) -> go.Figure:
    """Return an empty themed Plotly price canvas awaiting backend OHLCV GET data."""
    fig = go.Figure()
    fig.add_trace(
        go.Scatter(
            x=[],
            y=[],
            mode="lines",
            name=f"{symbol} Close",
            line={"color": COLORS["deep_burgundy"], "width": 2},
        )
    )
    apply_editorial_plotly_layout(
        fig,
        title=f"{symbol} — Price Trajectory ({start_date} to {end_date})",
        xaxis_title="Trading Date",
        yaxis_title="Price (INR ₹)",
        height=350,
    )
    return _add_pending_annotation(
        fig,
        "Historical price retrieval endpoint pending.<br>"
        "No synthetic prices are displayed.",
    )


def build_prepared_volume_chart(
    symbol: str,
    start_date: str,
    end_date: str,
) -> go.Figure:
    """Return an empty themed Plotly volume canvas awaiting backend OHLCV GET data."""
    fig = go.Figure()
    fig.add_trace(
        go.Bar(
            x=[],
            y=[],
            name=f"{symbol} Volume",
            marker_color=COLORS["dusty_wine"],
        )
    )
    apply_editorial_plotly_layout(
        fig,
        title=f"{symbol} — Traded Volume ({start_date} to {end_date})",
        xaxis_title="Trading Date",
        yaxis_title="Shares Traded",
        height=240,
    )
    return _add_pending_annotation(
        fig,
        "Volume series awaiting backend stock retrieval route.",
    )


def build_prepared_sentiment_distribution_chart(company_label: str) -> go.Figure:
    """Return an empty themed Plotly sentiment distribution canvas."""
    fig = go.Figure()
    fig.add_trace(
        go.Bar(
            x=["Positive", "Neutral", "Negative"],
            y=[0, 0, 0],
            marker_color=[
                COLORS["muted_green"],
                COLORS["antique_gold"],
                COLORS["muted_red"],
            ],
            hoverinfo="skip",
        )
    )
    apply_editorial_plotly_layout(
        fig,
        title=f"Sentiment Distribution — {company_label}",
        xaxis_title="FinBERT Classification",
        yaxis_title="Article Count / Share",
        height=310,
    )
    fig.update_yaxes(range=[0, 10])
    return _add_pending_annotation(
        fig,
        "FinBERT sentiment pipeline pending.<br>"
        "Probabilities will populate once news_articles are scored.",
    )


def build_prepared_sentiment_trend_chart(company_label: str) -> go.Figure:
    """Return an empty themed Plotly sentiment trend canvas."""
    fig = go.Figure()
    fig.add_trace(
        go.Scatter(
            x=[],
            y=[],
            mode="lines+markers",
            name="Net Sentiment",
            line={"color": COLORS["deep_burgundy"], "width": 2},
        )
    )
    apply_editorial_plotly_layout(
        fig,
        title=f"Historical Sentiment Trajectory — {company_label}",
        xaxis_title="Publication Date",
        yaxis_title="Polarity Score (-1.0 to +1.0)",
        height=310,
    )
    return _add_pending_annotation(
        fig,
        "Historical sentiment time series awaiting backend integration.",
    )


def build_sentiment_distribution_chart(
    company_label: str,
    counts: dict[str, int],
) -> go.Figure:
    """Build a bar chart of latest-per-article FinBERT class counts."""
    pos_count = int(counts.get("positive", 0))
    neu_count = int(counts.get("neutral", 0))
    neg_count = int(counts.get("negative", 0))
    total = pos_count + neu_count + neg_count

    fig = go.Figure()
    if total == 0:
        fig.add_trace(
            go.Bar(
                x=["Positive", "Neutral", "Negative"],
                y=[0, 0, 0],
                marker_color=[
                    COLORS["muted_green"],
                    COLORS["antique_gold"],
                    COLORS["muted_red"],
                ],
                hoverinfo="skip",
            )
        )
        apply_editorial_plotly_layout(
            fig,
            title=f"Sentiment Distribution — {company_label}",
            xaxis_title="FinBERT Classification",
            yaxis_title="Distinct Articles",
            height=310,
        )
        fig.update_yaxes(range=[0, 10])
        return _add_pending_annotation(
            fig,
            "No sentiment analyses recorded yet for this selection.<br>"
            "Select an article and click 'Analyse with FinBERT'.",
        )

    fig.add_trace(
        go.Bar(
            x=["Positive", "Neutral", "Negative"],
            y=[pos_count, neu_count, neg_count],
            marker_color=[
                COLORS["muted_green"],
                COLORS["antique_gold"],
                COLORS["muted_red"],
            ],
            text=[pos_count, neu_count, neg_count],
            textposition="auto",
        )
    )
    apply_editorial_plotly_layout(
        fig,
        title=f"Sentiment Distribution (Latest per Article) — {company_label}",
        xaxis_title="FinBERT Classification",
        yaxis_title="Distinct Articles",
        height=310,
    )
    fig.update_yaxes(rangemode="tozero", dtick=1 if total <= 10 else None)
    return fig


def build_sentiment_trend_chart(
    company_label: str,
    dates: list[str],
    mean_polarities: list[float],
) -> go.Figure:
    """Build an analysis-date mean polarity trend chart (positive - negative)."""
    fig = go.Figure()
    if not dates:
        fig.add_trace(
            go.Scatter(
                x=[],
                y=[],
                mode="lines+markers",
                name="Mean Polarity",
                line={"color": COLORS["deep_burgundy"], "width": 2},
            )
        )
        apply_editorial_plotly_layout(
            fig,
            title=f"Analysis-Date Sentiment Trend — {company_label}",
            xaxis_title="Analysis Date",
            yaxis_title="Mean Polarity (Pos - Neg)",
            height=310,
        )
        return _add_pending_annotation(
            fig,
            "No dated sentiment analyses available yet.<br>"
            "Analysis-date trend will appear once articles are scored.",
        )

    fig.add_trace(
        go.Scatter(
            x=dates,
            y=mean_polarities,
            mode="lines+markers",
            name="Mean Polarity",
            line={"color": COLORS["deep_burgundy"], "width": 2},
            marker={"color": COLORS["antique_gold"], "size": 7},
        )
    )
    apply_editorial_plotly_layout(
        fig,
        title=f"Analysis-Date Sentiment Trend — {company_label}",
        xaxis_title="Analysis Date",
        yaxis_title="Mean Polarity (Pos - Neg)",
        height=310,
    )
    fig.update_yaxes(range=[-1.05, 1.05], zeroline=True, zerolinecolor=COLORS["stone"])
    return fig


def build_prepared_risk_factors_chart(company_label: str) -> go.Figure:
    """Return an empty themed Plotly canvas for explainable risk-factor signals."""
    fig = go.Figure()
    fig.add_trace(
        go.Bar(
            x=[0, 0, 0, 0],
            y=[
                "Source Provenance Gap",
                "Headline-Body Divergence",
                "Uncorroborated Claim",
                "Abnormal Volatility Co-occurrence",
            ],
            orientation="h",
            marker_color=COLORS["dusty_wine"],
            hoverinfo="skip",
        )
    )
    apply_editorial_plotly_layout(
        fig,
        title=f"Explainable Signal Profile — {company_label}",
        xaxis_title="Observed Signal Weight (Pending)",
        yaxis_title="",
        height=300,
    )
    fig.update_xaxes(range=[0, 1])
    return _add_pending_annotation(
        fig,
        "Misinformation risk engine under development.<br>"
        "Only evidence-backed signal weights will render here.",
    )

