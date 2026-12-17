"""Financial analytics service for MarketMosaic using raw sqlite3 and Python stdlib.

Computes daily price changes, percentage returns, simple moving averages
(SMA 5/10/20), historical volatility, volume metrics, and price-volume
relationships from persisted `stock_data` observations without fabricating
missing market data or mixing distinct data sources silently.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone, tzinfo
import math
from pathlib import Path
import sqlite3
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.database import get_connection

try:
    MARKET_TIMEZONE: tzinfo = ZoneInfo("Asia/Kolkata")
except ZoneInfoNotFoundError:
    # Windows does not bundle IANA tzdata by default; IST is fixed at UTC+05:30.
    MARKET_TIMEZONE = timezone(timedelta(hours=5, minutes=30), name="Asia/Kolkata")

VALID_DATA_TYPES: frozenset[str] = frozenset({"live", "delayed", "historical"})
TRADING_DAYS_PER_YEAR: int = 252
ELEVATED_VOLUME_THRESHOLD: float = 1.2
MIN_VOLATILITY_RETURNS: int = 2
MIN_CORRELATION_PAIRS: int = 3
VOLUME_BASELINE_WINDOW: int = 20

CORRELATION_DISCLAIMER = (
    "Pearson correlation measures linear co-movement between absolute daily "
    "percentage returns and trading volume; correlation does not imply causation."
)


@dataclass(frozen=True)
class StockObservation:
    """Normalized market observation extracted from `stock_data`."""

    row_id: int
    recorded_at_raw: str
    recorded_at_ist: datetime
    market_date: date
    close_price: float | None
    volume: int | None
    data_source: str
    data_type: str


@dataclass(frozen=True)
class PriceMetrics:
    """Price change, percentage return, and simple moving average metrics."""

    latest_close_price: float | None
    previous_close_price: float | None
    daily_price_change: float | None
    daily_return_pct: float | None
    sma_5: float | None
    sma_10: float | None
    sma_20: float | None


@dataclass(frozen=True)
class VolatilityMetrics:
    """Sample standard deviation of daily decimal returns and annualized volatility.

    Assumes 252 trading days per year (`annualized = daily * sqrt(252)`).
    """

    daily_volatility: float | None
    annualized_volatility: float | None
    return_count: int
    trading_days_assumption: int = TRADING_DAYS_PER_YEAR


@dataclass(frozen=True)
class VolumeMetrics:
    """Daily volume, historical averages, and relative volume metrics."""

    latest_volume: int | None
    average_volume: float | None
    previous_20_avg_volume: float | None
    relative_volume: float | None
    volume_change: int | None
    volume_change_pct: float | None
    valid_volume_count: int


@dataclass(frozen=True)
class PriceVolumeAnalysis:
    """Price-volume regime classification and Pearson correlation summary."""

    classification: str
    elevated_volume_threshold: float
    pearson_correlation: float | None
    paired_observation_count: int
    note: str = CORRELATION_DISCLAIMER


@dataclass(frozen=True)
class CompanyAnalyticsSummary:
    """Complete analytics output for a single company, data_type, and data_source."""

    company_id: int
    data_type: str
    data_source: str | None
    observation_count: int
    valid_price_count: int
    duplicate_dates_skipped: int
    latest_recorded_at: str | None
    price_metrics: PriceMetrics
    volatility_metrics: VolatilityMetrics
    volume_metrics: VolumeMetrics
    price_volume_analysis: PriceVolumeAnalysis


def normalize_timestamp_ist(raw_timestamp: str) -> datetime:
    """Parse an ISO-8601 date or datetime string and normalize to Asia/Kolkata (IST).

    Date-only strings (``YYYY-MM-DD``) and naive ISO timestamps are interpreted
    as ``Asia/Kolkata`` local market time. Timezone-aware timestamps (including
    ``Z`` / UTC) are converted to ``Asia/Kolkata`` before deriving the trading date.
    """
    parsed = datetime.fromisoformat(raw_timestamp.strip())
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=MARKET_TIMEZONE)
    return parsed.astimezone(MARKET_TIMEZONE)


def deduplicate_observations_by_date(
    observations: Sequence[StockObservation],
) -> tuple[list[StockObservation], int]:
    """Sort observations chronologically and keep the latest entry per IST market date.

    Returns ``(deduplicated_sorted_observations, duplicate_dates_skipped)``.
    """
    ordered = sorted(
        observations,
        key=lambda obs: (obs.recorded_at_ist, obs.row_id),
    )
    by_date: dict[date, StockObservation] = {}
    duplicates = 0
    for obs in ordered:
        if obs.market_date in by_date:
            duplicates += 1
        by_date[obs.market_date] = obs

    deduplicated = sorted(by_date.values(), key=lambda obs: obs.market_date)
    return deduplicated, duplicates


def compute_sma(closes: Sequence[float], window: int) -> float | None:
    """Compute Simple Moving Average over the trailing ``window`` closes.

    Formula: ``SMA_k = sum(C_{n-k}, ..., C_{n-1}) / k``.
    Returns ``None`` if fewer than ``window`` observations are available.
    """
    if window <= 0:
        raise ValueError("SMA window must be positive.")
    if len(closes) < window:
        return None
    return sum(closes[-window:]) / window


def compute_price_metrics(observations: Sequence[StockObservation]) -> PriceMetrics:
    """Compute latest close, daily change, percentage return, and SMA 5/10/20.

    Daily price change and percentage return strictly require both of the two
    latest observations to have non-null ``close_price``; if either is ``NULL``,
    change and return are ``None`` rather than bridging across a missing day.
    SMAs (5, 10, 20) are computed over the trailing ``k`` non-null ``close_price``
    observations, returning ``None`` when fewer than ``k`` valid closes exist.
    """
    if not observations:
        return PriceMetrics(
            latest_close_price=None,
            previous_close_price=None,
            daily_price_change=None,
            daily_return_pct=None,
            sma_5=None,
            sma_10=None,
            sma_20=None,
        )

    latest = observations[-1].close_price
    previous = observations[-2].close_price if len(observations) >= 2 else None
    daily_change = (
        latest - previous
        if latest is not None and previous is not None
        else None
    )
    daily_return_pct = (
        ((latest - previous) / previous) * 100.0
        if latest is not None and previous is not None and previous != 0.0
        else None
    )

    valid_closes = [
        obs.close_price for obs in observations if obs.close_price is not None
    ]
    return PriceMetrics(
        latest_close_price=latest,
        previous_close_price=previous,
        daily_price_change=daily_change,
        daily_return_pct=daily_return_pct,
        sma_5=compute_sma(valid_closes, 5),
        sma_10=compute_sma(valid_closes, 10),
        sma_20=compute_sma(valid_closes, 20),
    )


def compute_daily_decimal_returns(
    observations: Sequence[StockObservation],
) -> list[float]:
    """Compute daily decimal returns ``(C_t - C_{t-1}) / C_{t-1}`` for adjacent valid closes.

    Pairs where either observation has ``close_price is None`` or ``prev == 0``
    are skipped so returns are never bridged across missing observations.
    """
    returns: list[float] = []
    for prev_obs, curr_obs in zip(observations, observations[1:]):
        if (
            prev_obs.close_price is None
            or curr_obs.close_price is None
            or prev_obs.close_price == 0.0
        ):
            continue
        returns.append((curr_obs.close_price - prev_obs.close_price) / prev_obs.close_price)
    return returns


def compute_historical_volatility(
    observations: Sequence[StockObservation],
) -> VolatilityMetrics:
    """Compute sample standard deviation of daily decimal returns and annualized volatility.

    Formulas:
        - ``r_t = (C_t - C_{t-1}) / C_{t-1}`` (adjacent valid ``close_price`` pairs only)
        - ``sigma_daily = sqrt(sum((r_t - mean_r)^2) / (m - 1))`` for ``m >= 2``
        - ``sigma_annualized = sigma_daily * sqrt(252)`` (assuming 252 trading days/year)
    """
    returns = compute_daily_decimal_returns(observations)
    m = len(returns)
    if m < MIN_VOLATILITY_RETURNS:
        return VolatilityMetrics(
            daily_volatility=None,
            annualized_volatility=None,
            return_count=m,
        )

    mean_r = sum(returns) / m
    variance = sum((r - mean_r) ** 2 for r in returns) / (m - 1)
    daily_vol = math.sqrt(variance)
    annualized_vol = daily_vol * math.sqrt(TRADING_DAYS_PER_YEAR)
    return VolatilityMetrics(
        daily_volatility=daily_vol,
        annualized_volatility=annualized_vol,
        return_count=m,
    )


def compute_volume_metrics(observations: Sequence[StockObservation]) -> VolumeMetrics:
    """Compute latest volume, averages, previous-20 average, and relative volume.

    ``previous_20_avg_volume`` averages up to the 20 most recent non-null volume
    observations strictly preceding the latest observation. ``NULL`` volumes are
    excluded rather than treated as zero.
    """
    non_null_volumes = [obs.volume for obs in observations if obs.volume is not None]
    if not observations:
        return VolumeMetrics(
            latest_volume=None,
            average_volume=None,
            previous_20_avg_volume=None,
            relative_volume=None,
            volume_change=None,
            volume_change_pct=None,
            valid_volume_count=0,
        )

    latest_volume = observations[-1].volume
    previous_obs_volume = observations[-2].volume if len(observations) >= 2 else None

    average_volume = (
        sum(non_null_volumes) / len(non_null_volumes) if non_null_volumes else None
    )

    prior_non_null_volumes = [
        obs.volume for obs in observations[:-1] if obs.volume is not None
    ]
    if prior_non_null_volumes:
        window = prior_non_null_volumes[-VOLUME_BASELINE_WINDOW:]
        previous_20_avg_volume: float | None = sum(window) / len(window)
    else:
        previous_20_avg_volume = None

    relative_volume = (
        latest_volume / previous_20_avg_volume
        if latest_volume is not None
        and previous_20_avg_volume is not None
        and previous_20_avg_volume > 0.0
        else None
    )

    volume_change = (
        latest_volume - previous_obs_volume
        if latest_volume is not None and previous_obs_volume is not None
        else None
    )
    volume_change_pct = (
        ((latest_volume - previous_obs_volume) / previous_obs_volume) * 100.0
        if latest_volume is not None
        and previous_obs_volume is not None
        and previous_obs_volume > 0
        else None
    )

    return VolumeMetrics(
        latest_volume=latest_volume,
        average_volume=average_volume,
        previous_20_avg_volume=previous_20_avg_volume,
        relative_volume=relative_volume,
        volume_change=volume_change,
        volume_change_pct=volume_change_pct,
        valid_volume_count=len(non_null_volumes),
    )


def compute_pearson_correlation(xs: Sequence[float], ys: Sequence[float]) -> float | None:
    """Compute Pearson correlation coefficient ``r`` for equal-length sequences.

    Returns ``None`` if fewer than 3 pairs exist or if either sequence has zero
    variance.
    """
    n = len(xs)
    if n != len(ys) or n < MIN_CORRELATION_PAIRS:
        return None

    mean_x = sum(xs) / n
    mean_y = sum(ys) / n
    dx = [x - mean_x for x in xs]
    dy = [y - mean_y for y in ys]

    sum_sq_x = sum(val * val for val in dx)
    sum_sq_y = sum(val * val for val in dy)
    denom = math.sqrt(sum_sq_x * sum_sq_y)
    if denom == 0.0:
        return None

    corr = sum(a * b for a, b in zip(dx, dy)) / denom
    return max(-1.0, min(1.0, corr))


def classify_price_volume(
    daily_return_pct: float | None,
    relative_volume: float | None,
) -> str:
    """Classify latest price-volume regime using the 1.2x elevated-volume threshold."""
    if daily_return_pct is None or relative_volume is None or daily_return_pct == 0.0:
        return "neutral"

    is_elevated = relative_volume >= ELEVATED_VOLUME_THRESHOLD
    if daily_return_pct > 0.0:
        return "high_volume_up" if is_elevated else "low_volume_up"
    return "high_volume_down" if is_elevated else "low_volume_down"


def compute_price_volume_analysis(
    observations: Sequence[StockObservation],
    daily_return_pct: float | None,
    relative_volume: float | None,
) -> PriceVolumeAnalysis:
    """Classify latest price-volume state and correlate |daily_return_pct| with volume."""
    classification = classify_price_volume(daily_return_pct, relative_volume)

    abs_returns: list[float] = []
    paired_volumes: list[float] = []
    for prev_obs, curr_obs in zip(observations, observations[1:]):
        if (
            prev_obs.close_price is None
            or curr_obs.close_price is None
            or prev_obs.close_price == 0.0
            or curr_obs.volume is None
        ):
            continue
        abs_ret_pct = abs(
            ((curr_obs.close_price - prev_obs.close_price) / prev_obs.close_price)
            * 100.0
        )
        abs_returns.append(abs_ret_pct)
        paired_volumes.append(float(curr_obs.volume))

    correlation = compute_pearson_correlation(abs_returns, paired_volumes)
    return PriceVolumeAnalysis(
        classification=classification,
        elevated_volume_threshold=ELEVATED_VOLUME_THRESHOLD,
        pearson_correlation=correlation,
        paired_observation_count=len(abs_returns),
    )


def _resolve_data_source(
    cursor: sqlite3.Cursor,
    company_id: int,
    data_type: str,
    data_source: str | None,
) -> str | None:
    """Resolve and enforce single-source isolation for stock_data queries."""
    if data_source is not None:
        cleaned = data_source.strip()
        if not cleaned:
            raise ValueError("data_source must not be blank when provided.")
        return cleaned

    rows = cursor.execute(
        "SELECT DISTINCT data_source FROM stock_data "
        "WHERE company_id = ? AND data_type = ? "
        "ORDER BY data_source ASC;",
        (company_id, data_type),
    ).fetchall()
    sources = [str(row["data_source"]) for row in rows]
    if not sources:
        return None
    if len(sources) > 1:
        joined = ", ".join(sources)
        raise ValueError(
            f"Multiple data sources found for company_id={company_id} and "
            f"data_type='{data_type}' ({joined}). Specify data_source explicitly."
        )
    return sources[0]


def _fetch_observations(
    cursor: sqlite3.Cursor,
    company_id: int,
    data_type: str,
    resolved_source: str,
) -> list[StockObservation]:
    """Fetch raw stock_data rows for one company/type/source and normalize timestamps."""
    rows = cursor.execute(
        """
        SELECT id, close_price, volume, recorded_at, data_source, data_type
        FROM stock_data
        WHERE company_id = ? AND data_type = ? AND data_source = ?
        ORDER BY recorded_at ASC, id ASC;
        """,
        (company_id, data_type, resolved_source),
    ).fetchall()

    observations: list[StockObservation] = []
    for row in rows:
        raw_ts = str(row["recorded_at"])
        norm_ist = normalize_timestamp_ist(raw_ts)
        observations.append(
            StockObservation(
                row_id=int(row["id"]),
                recorded_at_raw=raw_ts,
                recorded_at_ist=norm_ist,
                market_date=norm_ist.date(),
                close_price=(
                    float(row["close_price"]) if row["close_price"] is not None else None
                ),
                volume=int(row["volume"]) if row["volume"] is not None else None,
                data_source=str(row["data_source"]),
                data_type=str(row["data_type"]),
            )
        )
    return observations


def analyze_company_stock(
    company_id: int,
    data_type: str = "historical",
    data_source: str | None = None,
    db_path: Path | None = None,
) -> CompanyAnalyticsSummary:
    """Load stock_data for one company and compute all Day-2 financial analytics.

    Enforces single-source isolation, normalizes timestamps to Asia/Kolkata
    (IST), deduplicates duplicate IST market dates (keeping the latest entry
    per IST calendar date), and computes metrics strictly from ``close_price``
    and non-null ``volume``.
    """
    cleaned_type = data_type.strip().lower()
    if cleaned_type not in VALID_DATA_TYPES:
        allowed = ", ".join(sorted(VALID_DATA_TYPES))
        raise ValueError(f"Invalid data_type '{data_type}'. Must be one of: {allowed}.")

    conn = get_connection(db_path)
    try:
        cursor = conn.cursor()
        resolved_source = _resolve_data_source(
            cursor, company_id, cleaned_type, data_source
        )
        if resolved_source is None:
            empty_price = compute_price_metrics([])
            empty_vol = compute_historical_volatility([])
            empty_volume = compute_volume_metrics([])
            empty_pv = compute_price_volume_analysis([], None, None)
            return CompanyAnalyticsSummary(
                company_id=company_id,
                data_type=cleaned_type,
                data_source=None,
                observation_count=0,
                valid_price_count=0,
                duplicate_dates_skipped=0,
                latest_recorded_at=None,
                price_metrics=empty_price,
                volatility_metrics=empty_vol,
                volume_metrics=empty_volume,
                price_volume_analysis=empty_pv,
            )

        raw_observations = _fetch_observations(
            cursor, company_id, cleaned_type, resolved_source
        )
    finally:
        conn.close()

    observations, duplicates_skipped = deduplicate_observations_by_date(raw_observations)
    valid_closes = [
        obs.close_price for obs in observations if obs.close_price is not None
    ]

    price_metrics = compute_price_metrics(observations)
    volatility_metrics = compute_historical_volatility(observations)
    volume_metrics = compute_volume_metrics(observations)
    price_volume_analysis = compute_price_volume_analysis(
        observations=observations,
        daily_return_pct=price_metrics.daily_return_pct,
        relative_volume=volume_metrics.relative_volume,
    )

    return CompanyAnalyticsSummary(
        company_id=company_id,
        data_type=cleaned_type,
        data_source=resolved_source,
        observation_count=len(observations),
        valid_price_count=len(valid_closes),
        duplicate_dates_skipped=duplicates_skipped,
        latest_recorded_at=observations[-1].recorded_at_raw if observations else None,
        price_metrics=price_metrics,
        volatility_metrics=volatility_metrics,
        volume_metrics=volume_metrics,
        price_volume_analysis=price_volume_analysis,
    )
