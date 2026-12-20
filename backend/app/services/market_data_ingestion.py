"""Historical daily OHLCV ingestion from Yahoo Finance's free v8 chart JSON endpoint.

Uses `httpx` directly (no `yfinance` dependency), validates every bar using
MarketMosaic's OHLCV rules, and persists idempotently into `stock_data` via
raw `sqlite3` using the existing unique observation constraint.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
import math
from pathlib import Path
import sqlite3
import time
from typing import Any

import httpx

from app.database import get_connection
from app.services.financial_analytics import MARKET_TIMEZONE
from app.services.stock_csv_ingestion import INSERT_STOCK_DATA_SQL

YAHOO_FINANCE_CHART_URL: str = "https://query1.finance.yahoo.com/v8/finance/chart"
DEFAULT_DATA_SOURCE: str = "yahoo_finance_chart"
DEFAULT_DATA_TYPE: str = "historical"
DEFAULT_RANGE: str = "1y"
DEFAULT_INTERVAL: str = "1d"
DEFAULT_TIMEOUT_SECONDS: float = 15.0
DEFAULT_REQUEST_DELAY_SECONDS: float = 0.75
DEFAULT_USER_AGENT: str = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)

# Explicit NSE -> Yahoo Finance ticker mapping for the 8 seeded companies.
NSE_TO_YAHOO_TICKERS: dict[str, str] = {
    "HDFCBANK": "HDFCBANK.NS",
    "ICICIBANK": "ICICIBANK.NS",
    "TCS": "TCS.NS",
    "INFY": "INFY.NS",
    "RELIANCE": "RELIANCE.NS",
    # Per NSE Circular NSE/CML/70875 (effective Oct 24, 2025), TATAMOTORS symbol
    # changed to TMPV (Tata Motors Passenger Vehicles Limited). TMCV.NS is the
    # separately listed Commercial Vehicles business and is intentionally excluded.
    "TATAMOTORS": "TMPV.NS",
    "ITC": "ITC.NS",
    "SUNPHARMA": "SUNPHARMA.NS",
}


class MarketDataProviderError(RuntimeError):
    """Raised when Yahoo Finance chart requests fail or return unusable data."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


@dataclass(frozen=True)
class RawDailyBar:
    """Single raw daily OHLCV observation extracted from Yahoo Finance JSON."""

    recorded_at: str
    open_price: Any
    high_price: Any
    low_price: Any
    close_price: Any
    volume: Any


@dataclass(frozen=True)
class ValidatedDailyBar:
    """Validated OHLCV observation ready for SQLite persistence."""

    recorded_at: str
    open_price: float
    high_price: float
    low_price: float
    close_price: float
    volume: int


@dataclass(frozen=True)
class CompanyMarketDataReport:
    """Per-company coverage and outcome summary for historical OHLCV ingestion."""

    symbol: str
    yahoo_ticker: str
    status: str  # "ok" or "failed"
    fetched_count: int = 0
    inserted_count: int = 0
    skipped_count: int = 0
    rejected_count: int = 0
    earliest_date: str | None = None
    latest_date: str | None = None
    error: str | None = None


@dataclass(frozen=True)
class HistoricalIngestionSummary:
    """Aggregate summary returned by `ingest_historical_market_data`."""

    data_source: str
    data_type: str
    range_requested: str
    companies_succeeded: int
    companies_failed: int
    total_fetched: int
    total_inserted: int
    total_skipped: int
    total_rejected: int
    collected_at: str
    company_reports: tuple[CompanyMarketDataReport, ...]


def resolve_yahoo_ticker(symbol: str, exchange: str = "NSE") -> str:
    """Map a tracked company symbol to its Yahoo Finance ticker."""
    cleaned = symbol.strip().upper()
    if cleaned in NSE_TO_YAHOO_TICKERS:
        return NSE_TO_YAHOO_TICKERS[cleaned]
    suffix = ".NS" if exchange.strip().upper() == "NSE" else ".BO"
    return f"{cleaned}{suffix}"


def _timestamp_to_ist_date(ts: Any) -> str:
    """Convert a UNIX epoch timestamp into an IST YYYY-MM-DD trading date string."""
    if isinstance(ts, bool) or not isinstance(ts, (int, float)) or not math.isfinite(ts):
        raise ValueError(f"Invalid UNIX timestamp: {ts!r}.")
    dt = datetime.fromtimestamp(float(ts), tz=timezone.utc).astimezone(MARKET_TIMEZONE)
    return dt.date().isoformat()


def _validate_positive_price(value: Any, field_name: str) -> float:
    """Ensure a price value is a finite positive float."""
    if value is None or isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"Missing or non-numeric '{field_name}': {value!r}.")
    num = float(value)
    if not math.isfinite(num) or num <= 0.0:
        raise ValueError(f"Field '{field_name}' must be finite and > 0, got {value!r}.")
    return num


def _validate_non_negative_volume(value: Any) -> int:
    """Ensure volume is a finite non-negative integer (reject fractional values)."""
    if value is None or isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"Missing or non-numeric 'volume': {value!r}.")
    if isinstance(value, float):
        if not math.isfinite(value) or value < 0:
            raise ValueError(f"Field 'volume' must be finite and non-negative, got {value!r}.")
        if not value.is_integer():
            raise ValueError(f"Field 'volume' must be an integer, got fractional value {value!r}.")
        return int(value)
    if value < 0:
        raise ValueError(f"Field 'volume' must be non-negative, got {value!r}.")
    return value


def validate_daily_bar(raw: RawDailyBar) -> ValidatedDailyBar:
    """Validate OHLC completeness, numeric bounds, and bar consistency."""
    open_p = _validate_positive_price(raw.open_price, "open")
    high_p = _validate_positive_price(raw.high_price, "high")
    low_p = _validate_positive_price(raw.low_price, "low")
    close_p = _validate_positive_price(raw.close_price, "close")
    volume = _validate_non_negative_volume(raw.volume)

    if low_p > high_p:
        raise ValueError(f"low ({low_p}) exceeds high ({high_p}).")
    if not (low_p <= open_p <= high_p):
        raise ValueError(f"open ({open_p}) outside [low={low_p}, high={high_p}].")
    if not (low_p <= close_p <= high_p):
        raise ValueError(f"close ({close_p}) outside [low={low_p}, high={high_p}].")

    return ValidatedDailyBar(
        recorded_at=raw.recorded_at,
        open_price=open_p,
        high_price=high_p,
        low_price=low_p,
        close_price=close_p,
        volume=volume,
    )


def parse_yahoo_chart_payload(payload: Any, ticker: str) -> list[RawDailyBar]:
    """Parse raw daily OHLCV bars from a Yahoo Finance v8 chart JSON payload."""
    if not isinstance(payload, dict):
        raise MarketDataProviderError(f"Yahoo Finance returned non-object JSON for {ticker}.")

    chart = payload.get("chart")
    if not isinstance(chart, dict):
        raise MarketDataProviderError(f"Missing 'chart' object in Yahoo Finance response for {ticker}.")

    error_obj = chart.get("error")
    if error_obj:
        desc = error_obj.get("description") if isinstance(error_obj, dict) else str(error_obj)
        raise MarketDataProviderError(f"Yahoo Finance error for {ticker}: {desc}")

    results = chart.get("result")
    if not isinstance(results, list) or not results or not isinstance(results[0], dict):
        raise MarketDataProviderError(f"No chart result returned by Yahoo Finance for {ticker}.")

    series = results[0]
    timestamps = series.get("timestamp")
    if not isinstance(timestamps, list) or not timestamps:
        raise MarketDataProviderError(f"No timestamps returned by Yahoo Finance for {ticker}.")

    indicators = series.get("indicators")
    quotes = indicators.get("quote") if isinstance(indicators, dict) else None
    if not isinstance(quotes, list) or not quotes or not isinstance(quotes[0], dict):
        raise MarketDataProviderError(f"Missing OHLCV quote data for {ticker}.")

    quote = quotes[0]
    opens = quote.get("open") or []
    highs = quote.get("high") or []
    lows = quote.get("low") or []
    closes = quote.get("close") or []
    volumes = quote.get("volume") or []

    bars: list[RawDailyBar] = []
    for idx, ts in enumerate(timestamps):
        recorded_at = _timestamp_to_ist_date(ts)
        bars.append(
            RawDailyBar(
                recorded_at=recorded_at,
                open_price=opens[idx] if idx < len(opens) else None,
                high_price=highs[idx] if idx < len(highs) else None,
                low_price=lows[idx] if idx < len(lows) else None,
                close_price=closes[idx] if idx < len(closes) else None,
                volume=volumes[idx] if idx < len(volumes) else None,
            )
        )
    return bars


def fetch_yahoo_daily_bars(
    ticker: str,
    *,
    range_period: str = DEFAULT_RANGE,
    interval: str = DEFAULT_INTERVAL,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    http_client: httpx.Client | None = None,
) -> list[RawDailyBar]:
    """Fetch daily historical bars for one Yahoo Finance ticker using httpx."""
    url = f"{YAHOO_FINANCE_CHART_URL}/{ticker}"
    params = {
        "range": range_period,
        "interval": interval,
        "events": "history",
    }
    headers = {
        "User-Agent": DEFAULT_USER_AGENT,
        "Accept": "application/json",
    }

    try:
        if http_client is not None:
            response = http_client.get(url, params=params, headers=headers, timeout=timeout)
        else:
            with httpx.Client(timeout=timeout) as client:
                response = client.get(url, params=params, headers=headers)
    except httpx.TimeoutException as exc:
        raise MarketDataProviderError(
            f"Yahoo Finance request timed out after {timeout:.1f}s for {ticker}."
        ) from exc
    except httpx.RequestError as exc:
        raise MarketDataProviderError(
            f"Network error contacting Yahoo Finance for {ticker}: {exc}"
        ) from exc

    if response.status_code == 429:
        raise MarketDataProviderError(
            f"Yahoo Finance rate limit exceeded (429) for {ticker}.",
            status_code=429,
        )
    if response.status_code == 404:
        raise MarketDataProviderError(
            f"Yahoo Finance ticker not found (404): {ticker}.",
            status_code=404,
        )
    if response.status_code >= 400:
        raise MarketDataProviderError(
            f"Yahoo Finance HTTP {response.status_code} for {ticker}.",
            status_code=response.status_code,
        )

    try:
        payload = response.json()
    except ValueError as exc:
        raise MarketDataProviderError(
            f"Yahoo Finance returned invalid JSON for {ticker}.",
            status_code=response.status_code,
        ) from exc

    return parse_yahoo_chart_payload(payload, ticker=ticker)


def _persist_company_bars(
    conn: sqlite3.Connection,
    *,
    company_id: int,
    bars: list[ValidatedDailyBar],
    collected_at: str,
    data_source: str,
    data_type: str,
) -> tuple[int, int]:
    """Insert validated bars for one company with ON CONFLICT DO NOTHING deduplication."""
    inserted = 0
    skipped = 0
    cursor = conn.cursor()
    for bar in bars:
        cursor.execute(
            INSERT_STOCK_DATA_SQL,
            (
                company_id,
                bar.close_price,
                bar.open_price,
                bar.high_price,
                bar.low_price,
                bar.close_price,
                bar.volume,
                bar.recorded_at,
                collected_at,
                data_source,
                data_type,
            ),
        )
        if cursor.rowcount == 1:
            inserted += 1
        else:
            skipped += 1
    conn.commit()
    return inserted, skipped


def _load_companies(
    conn: sqlite3.Connection,
    symbol: str | None = None,
) -> list[tuple[int, str, str]]:
    """Load tracked companies (id, symbol, exchange) from SQLite."""
    if symbol is not None and symbol.strip():
        rows = conn.execute(
            "SELECT id, symbol, exchange FROM companies WHERE UPPER(symbol) = UPPER(?) ORDER BY id ASC;",
            (symbol.strip(),),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT id, symbol, exchange FROM companies ORDER BY id ASC;"
        ).fetchall()
    return [(int(r["id"]), str(r["symbol"]), str(r["exchange"])) for r in rows]


def ingest_historical_market_data(
    *,
    db_path: Path | None = None,
    symbol: str | None = None,
    range_period: str = DEFAULT_RANGE,
    data_source: str = DEFAULT_DATA_SOURCE,
    data_type: str = DEFAULT_DATA_TYPE,
    request_delay_seconds: float = DEFAULT_REQUEST_DELAY_SECONDS,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    http_client: httpx.Client | None = None,
    ticker_overrides: dict[str, str] | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> HistoricalIngestionSummary:
    """Fetch, validate, and persist daily historical OHLCV bars for tracked companies."""
    collected_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    overrides = {k.upper(): v for k, v in (ticker_overrides or {}).items()}

    conn = get_connection(db_path)
    try:
        companies = _load_companies(conn, symbol=symbol)
        if symbol is not None and symbol.strip() and not companies:
            raise LookupError(f"Company with symbol '{symbol.strip().upper()}' was not found.")

        reports: list[CompanyMarketDataReport] = []
        succeeded = 0
        failed = 0
        total_fetched = 0
        total_inserted = 0
        total_skipped = 0
        total_rejected = 0

        for idx, (company_id, sym, exchange) in enumerate(companies):
            if idx > 0 and request_delay_seconds > 0:
                sleep_fn(request_delay_seconds)

            ticker = overrides.get(sym.upper()) or resolve_yahoo_ticker(sym, exchange)
            try:
                raw_bars = fetch_yahoo_daily_bars(
                    ticker,
                    range_period=range_period,
                    interval=DEFAULT_INTERVAL,
                    timeout=timeout,
                    http_client=http_client,
                )
            except MarketDataProviderError as exc:
                failed += 1
                reports.append(
                    CompanyMarketDataReport(
                        symbol=sym,
                        yahoo_ticker=ticker,
                        status="failed",
                        error=str(exc),
                    )
                )
                continue

            valid_bars: list[ValidatedDailyBar] = []
            rejected_count = 0
            for raw in raw_bars:
                try:
                    valid_bars.append(validate_daily_bar(raw))
                except ValueError:
                    rejected_count += 1

            try:
                inserted, skipped = _persist_company_bars(
                    conn,
                    company_id=company_id,
                    bars=valid_bars,
                    collected_at=collected_at,
                    data_source=data_source,
                    data_type=data_type,
                )
            except sqlite3.Error as exc:
                conn.rollback()
                failed += 1
                reports.append(
                    CompanyMarketDataReport(
                        symbol=sym,
                        yahoo_ticker=ticker,
                        status="failed",
                        fetched_count=len(raw_bars),
                        rejected_count=rejected_count,
                        error=f"SQLite persistence failed: {exc}",
                    )
                )
                continue

            dates = sorted(bar.recorded_at for bar in valid_bars)
            earliest = dates[0] if dates else None
            latest = dates[-1] if dates else None

            succeeded += 1
            total_fetched += len(raw_bars)
            total_inserted += inserted
            total_skipped += skipped
            total_rejected += rejected_count

            reports.append(
                CompanyMarketDataReport(
                    symbol=sym,
                    yahoo_ticker=ticker,
                    status="ok",
                    fetched_count=len(raw_bars),
                    inserted_count=inserted,
                    skipped_count=skipped,
                    rejected_count=rejected_count,
                    earliest_date=earliest,
                    latest_date=latest,
                )
            )

        return HistoricalIngestionSummary(
            data_source=data_source,
            data_type=data_type,
            range_requested=range_period,
            companies_succeeded=succeeded,
            companies_failed=failed,
            total_fetched=total_fetched,
            total_inserted=total_inserted,
            total_skipped=total_skipped,
            total_rejected=total_rejected,
            collected_at=collected_at,
            company_reports=tuple(reports),
        )
    finally:
        conn.close()
