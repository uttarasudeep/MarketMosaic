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
                "size": 19,
                "color": COLORS["espresso"],
            },
        },
        height=height,
        margin={"l": 56, "r": 24, "t": 54, "b": 48},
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
            "title": {"text": xaxis_title, "standoff": 10},
            "showgrid": True,
            "gridcolor": COLORS["stone"],
            "gridwidth": 1,
            "linecolor": COLORS["stone"],
            "tickfont": {"family": "IBM Plex Mono, monospace", "size": 11},
            "zeroline": False,
        },
        yaxis={
            "title": {"text": yaxis_title, "standoff": 10},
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


def build_price_chart(
    symbol: str,
    dates: list[str],
    closes: list[float | None],
    start_date: str,
    end_date: str,
    *,
    sma_5: float | None = None,
    sma_10: float | None = None,
    sma_20: float | None = None,
) -> go.Figure:
    """Build a closing-price line chart with optional backend scalar SMA reference lines."""
    fig = go.Figure()
    if not dates:
        return build_prepared_price_chart(symbol=symbol, start_date=start_date, end_date=end_date)

    fig.add_trace(
        go.Scatter(
            x=dates,
            y=closes,
            mode="lines",
            name=f"{symbol} Close",
            line={"color": COLORS["deep_burgundy"], "width": 2.2},
            connectgaps=False,
        )
    )

    sma_specs = (
        ("SMA 5 (latest)", sma_5, COLORS["antique_gold"], "dot"),
        ("SMA 10 (latest)", sma_10, COLORS["dusty_wine"], "dash"),
        ("SMA 20 (latest)", sma_20, COLORS["muted_green"], "dashdot"),
    )
    for label, value, color, dash in sma_specs:
        if value is not None:
            fig.add_hline(
                y=value,
                line_dash=dash,
                line_color=color,
                line_width=1.3,
                annotation_text=f"{label}: ₹{value:,.2f}",
                annotation_position="top left",
                annotation_font={"family": "IBM Plex Mono, monospace", "size": 10, "color": color},
            )

    apply_editorial_plotly_layout(
        fig,
        title=f"{symbol} — Historical Closing Price ({start_date} to {end_date})",
        xaxis_title="Trading Date",
        yaxis_title="Close Price (INR ₹)",
        height=370,
    )
    return fig


def build_volume_chart(
    symbol: str,
    dates: list[str],
    volumes: list[int | None],
    start_date: str,
    end_date: str,
) -> go.Figure:
    """Build a traded-volume bar chart from persisted OHLCV records."""
    fig = go.Figure()
    if not dates:
        return build_prepared_volume_chart(symbol=symbol, start_date=start_date, end_date=end_date)

    fig.add_trace(
        go.Bar(
            x=dates,
            y=volumes,
            name=f"{symbol} Volume",
            marker_color=COLORS["dusty_wine"],
        )
    )
    apply_editorial_plotly_layout(
        fig,
        title=f"{symbol} — Traded Volume ({start_date} to {end_date})",
        xaxis_title="Trading Date",
        yaxis_title="Shares Traded",
        height=260,
    )
    fig.update_yaxes(rangemode="tozero")
    return fig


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


def build_risk_distribution_chart(
    scope_label: str,
    counts: dict[str, int],
) -> go.Figure:
    """Build a Burgundy/Sand bar chart of risk classifications across assessments."""
    ordered_levels = ["Low", "Moderate", "High", "Critical", "Insufficient Data"]
    values = [int(counts.get(level, 0)) for level in ordered_levels]
    total = sum(values)
    palette = [
        COLORS["muted_green"],
        COLORS["antique_gold"],
        COLORS["dusty_wine"],
        COLORS["muted_red"],
        COLORS["muted_taupe"],
    ]

    fig = go.Figure()
    if total == 0:
        fig.add_trace(
            go.Bar(
                x=ordered_levels,
                y=[0, 0, 0, 0, 0],
                marker_color=palette,
                hoverinfo="skip",
            )
        )
        apply_editorial_plotly_layout(
            fig,
            title=f"Risk Classification Distribution — {scope_label}",
            xaxis_title="Risk Classification",
            yaxis_title="Assessed Records",
            height=310,
        )
        fig.update_yaxes(range=[0, 10])
        return _add_pending_annotation(
            fig,
            "No risk assessments recorded yet for this scope.<br>"
            "Select an article below and click 'Assess Misinformation Risk'.",
        )

    fig.add_trace(
        go.Bar(
            x=ordered_levels,
            y=values,
            marker_color=palette,
            text=values,
            textposition="auto",
        )
    )
    apply_editorial_plotly_layout(
        fig,
        title=f"Risk Classification Distribution — {scope_label}",
        xaxis_title="Risk Classification",
        yaxis_title="Assessed Records",
        height=310,
    )
    fig.update_yaxes(rangemode="tozero", dtick=1 if total <= 10 else None)
    return fig


def build_risk_factor_scores_chart(
    assessment_label: str,
    factors: list[object],
) -> go.Figure:
    """Plot evaluated indicator scores (0-100), explicitly excluding unavailable factors."""
    evaluated = [
        f
        for f in factors
        if getattr(f, "status", None) in {"normal", "suspicious"}
        and getattr(f, "score", None) is not None
    ]

    fig = go.Figure()
    if not evaluated:
        fig.add_trace(
            go.Bar(
                x=[0],
                y=["No Evaluated Indicators"],
                orientation="h",
                marker_color=COLORS["stone"],
                hoverinfo="skip",
            )
        )
        apply_editorial_plotly_layout(
            fig,
            title=f"Evaluated Indicator Scores — {assessment_label}",
            xaxis_title="Indicator Score (0–100)",
            yaxis_title="",
            height=290,
        )
        fig.update_xaxes(range=[0, 100])
        return _add_pending_annotation(
            fig,
            "Zero scorable indicators were available for this assessment.<br>"
            "Unavailable indicators are excluded rather than plotted as zero.",
        )

    labels = [str(getattr(f, "label", getattr(f, "name", ""))) for f in evaluated]
    scores = [float(getattr(f, "score")) for f in evaluated]
    statuses = [str(getattr(f, "status")) for f in evaluated]
    bar_colors = [
        COLORS["muted_red"] if st_val == "suspicious" else COLORS["deep_burgundy"]
        for st_val in statuses
    ]

    fig.add_trace(
        go.Bar(
            x=scores,
            y=labels,
            orientation="h",
            marker_color=bar_colors,
            text=[f"{sc:.1f}" for sc in scores],
            textposition="auto",
        )
    )
    apply_editorial_plotly_layout(
        fig,
        title=f"Evaluated Indicator Scores — {assessment_label}",
        xaxis_title="Indicator Score (0–100, excluding unavailable)",
        yaxis_title="",
        height=max(260, 75 + 48 * len(evaluated)),
    )
    fig.update_xaxes(range=[0, 105])
    return fig


def build_risk_history_trend_chart(
    article_label: str,
    history_items: list[object],
) -> go.Figure:
    """Plot chronological risk score history, excluding NULL scores."""
    chronological = list(reversed(history_items))
    scored = [
        item for item in chronological if getattr(item, "risk_score", None) is not None
    ]

    fig = go.Figure()
    if not scored:
        fig.add_trace(
            go.Scatter(
                x=[],
                y=[],
                mode="lines+markers",
                name="Risk Score",
                line={"color": COLORS["deep_burgundy"], "width": 2},
            )
        )
        apply_editorial_plotly_layout(
            fig,
            title=f"Assessment Score History — {article_label}",
            xaxis_title="Assessment Timestamp",
            yaxis_title="Risk Score (0–100)",
            height=290,
        )
        return _add_pending_annotation(
            fig,
            "No numeric risk scores available in assessment history.<br>"
            "Records with NULL scores are omitted from the numeric trend.",
        )

    x_labels = [
        f"#{getattr(item, 'id')} ({getattr(item, 'assessed_at')})"
        for item in scored
    ]
    y_scores = [float(getattr(item, "risk_score")) for item in scored]

    fig.add_trace(
        go.Scatter(
            x=x_labels,
            y=y_scores,
            mode="lines+markers",
            name="Risk Score",
            line={"color": COLORS["deep_burgundy"], "width": 2},
            marker={"color": COLORS["antique_gold"], "size": 8},
        )
    )
    apply_editorial_plotly_layout(
        fig,
        title=f"Assessment Score History — {article_label}",
        xaxis_title="Assessment Run (Chronological)",
        yaxis_title="Risk Score (0–100)",
        height=290,
    )
    fig.update_yaxes(range=[0, 105])
    return fig

