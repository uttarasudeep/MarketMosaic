"""Raw sqlite3 query service for persisted OHLCV records in `stock_data`.

Reuses the existing `get_connection` helper and delegates all metric
calculations to `app.services.financial_analytics` without duplicating math.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from pathlib import Path
import sqlite3

from app.database import get_connection
from app.services.financial_analytics import (
    VALID_DATA_TYPES,
    CompanyAnalyticsSummary,
    analyze_company_stock,
)


@dataclass(frozen=True)
class MarketDataRecord:
    """Single persisted OHLCV observation joined with company metadata."""

    id: int
    company_id: int
    symbol: str
    company_name: str
    price: float
    open_price: float | None
    high_price: float | None
    low_price: float | None
    close_price: float | None
    volume: int | None
    recorded_at: str
    collected_at: str | None
    data_source: str
    data_type: str


@dataclass(frozen=True)
class MarketDataQueryResult:
    """Result set returned by `query_market_data`."""

    symbol: str | None
    company_id: int | None
    company_name: str | None
    data_type: str | None
    data_source: str | None
    available_sources: tuple[str, ...]
    start_date: str | None
    end_date: str | None
    total: int
    items: tuple[MarketDataRecord, ...]
    analytics: CompanyAnalyticsSummary | None


def _parse_optional_iso_date(raw_value: str | None, field_name: str) -> str | None:
    """Validate an optional YYYY-MM-DD calendar date filter."""
    if raw_value is None:
        return None
    cleaned = raw_value.strip()
    if not cleaned:
        raise ValueError(f"Query parameter '{field_name}' must not be blank when provided.")
    if len(cleaned) != 10:
        raise ValueError(
            f"Query parameter '{field_name}' must be in YYYY-MM-DD format, got {raw_value!r}."
        )
    try:
        parsed = date.fromisoformat(cleaned)
    except ValueError as exc:
        raise ValueError(
            f"Query parameter '{field_name}' is not a valid calendar date: {raw_value!r}."
        ) from exc
    return parsed.isoformat()


def _clean_optional_text(raw_value: str | None, field_name: str, *, upper: bool = False) -> str | None:
    """Trim an optional filter string and reject whitespace-only values."""
    if raw_value is None:
        return None
    cleaned = raw_value.strip()
    if not cleaned:
        raise ValueError(f"Query parameter '{field_name}' must not be blank when provided.")
    return cleaned.upper() if upper else cleaned


def _clean_optional_data_type(raw_value: str | None) -> str | None:
    """Validate optional data_type against allowed stock_data tiers."""
    cleaned = _clean_optional_text(raw_value, "data_type")
    if cleaned is None:
        return None
    normalized = cleaned.lower()
    if normalized not in VALID_DATA_TYPES:
        allowed = ", ".join(sorted(VALID_DATA_TYPES))
        raise ValueError(
            f"Invalid data_type '{raw_value}'. Must be one of: {allowed}."
        )
    return normalized


def _lookup_company(
    cursor: sqlite3.Cursor,
    symbol: str,
) -> tuple[int, str, str]:
    """Resolve a tracked company by ticker symbol or raise LookupError."""
    row = cursor.execute(
        "SELECT id, symbol, name FROM companies WHERE UPPER(symbol) = UPPER(?);",
        (symbol,),
    ).fetchone()
    if row is None:
        raise LookupError(f"Company with symbol '{symbol}' was not found.")
    return int(row["id"]), str(row["symbol"]), str(row["name"])


def _row_to_record(row: sqlite3.Row) -> MarketDataRecord:
    """Map a joined stock_data sqlite3.Row to MarketDataRecord."""
    return MarketDataRecord(
        id=int(row["id"]),
        company_id=int(row["company_id"]),
        symbol=str(row["symbol"]),
        company_name=str(row["company_name"]),
        price=float(row["price"]),
        open_price=float(row["open_price"]) if row["open_price"] is not None else None,
        high_price=float(row["high_price"]) if row["high_price"] is not None else None,
        low_price=float(row["low_price"]) if row["low_price"] is not None else None,
        close_price=float(row["close_price"]) if row["close_price"] is not None else None,
        volume=int(row["volume"]) if row["volume"] is not None else None,
        recorded_at=str(row["recorded_at"]),
        collected_at=str(row["collected_at"]) if row["collected_at"] is not None else None,
        data_source=str(row["data_source"]),
        data_type=str(row["data_type"]),
    )


def query_market_data(
    *,
    db_path: Path | None = None,
    symbol: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    data_type: str | None = None,
    data_source: str | None = None,
    include_analytics: bool = True,
) -> MarketDataQueryResult:
    """Query persisted OHLCV observations ordered chronologically.

    Raises:
        ValueError: On invalid date formats, inverted date ranges, blank filters,
            or unsupported `data_type` values.
        LookupError: When `symbol` is provided but does not exist in `companies`.
        sqlite3.Error: On unexpected database errors.
    """
    cleaned_symbol = _clean_optional_text(symbol, "symbol", upper=True)
    cleaned_start = _parse_optional_iso_date(start_date, "start_date")
    cleaned_end = _parse_optional_iso_date(end_date, "end_date")
    cleaned_type = _clean_optional_data_type(data_type)
    cleaned_source = _clean_optional_text(data_source, "data_source")

    if cleaned_start is not None and cleaned_end is not None and cleaned_start > cleaned_end:
        raise ValueError(
            f"start_date ({cleaned_start}) cannot be after end_date ({cleaned_end})."
        )

    company_id: int | None = None
    company_name: str | None = None
    resolved_symbol: str | None = cleaned_symbol

    conn = get_connection(db_path)
    try:
        cursor = conn.cursor()
        if cleaned_symbol is not None:
            company_id, resolved_symbol, company_name = _lookup_company(
                cursor, cleaned_symbol
            )

        where_clauses: list[str] = []
        params: list[str | int] = []

        if company_id is not None:
            where_clauses.append("s.company_id = ?")
            params.append(company_id)
        if cleaned_type is not None:
            where_clauses.append("s.data_type = ?")
            params.append(cleaned_type)
        if cleaned_source is not None:
            where_clauses.append("s.data_source = ?")
            params.append(cleaned_source)
        if cleaned_start is not None:
            where_clauses.append("SUBSTR(s.recorded_at, 1, 10) >= ?")
            params.append(cleaned_start)
        if cleaned_end is not None:
            where_clauses.append("SUBSTR(s.recorded_at, 1, 10) <= ?")
            params.append(cleaned_end)

        where_sql = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""

        sources_sql = f"""
        SELECT DISTINCT s.data_source
        FROM stock_data s
        INNER JOIN companies c ON s.company_id = c.id
        {where_sql}
        ORDER BY s.data_source ASC;
        """
        available_sources = tuple(
            str(row["data_source"])
            for row in cursor.execute(sources_sql, tuple(params)).fetchall()
        )

        select_sql = f"""
        SELECT
            s.id,
            s.company_id,
            c.symbol,
            c.name AS company_name,
            s.price,
            s.open_price,
            s.high_price,
            s.low_price,
            s.close_price,
            s.volume,
            s.recorded_at,
            s.collected_at,
            s.data_source,
            s.data_type
        FROM stock_data s
        INNER JOIN companies c ON s.company_id = c.id
        {where_sql}
        ORDER BY s.recorded_at ASC, s.id ASC;
        """
        rows = cursor.execute(select_sql, tuple(params)).fetchall()
        items = tuple(_row_to_record(row) for row in rows)
    finally:
        conn.close()

    analytics: CompanyAnalyticsSummary | None = None
    if include_analytics and company_id is not None:
        analytics_type = cleaned_type or "historical"
        analytics_source: str | None = cleaned_source
        if analytics_source is None and len(available_sources) == 1:
            analytics_source = available_sources[0]

        # Delegate strictly to existing financial_analytics service without mixing sources.
        if analytics_source is not None or not available_sources:
            try:
                analytics = analyze_company_stock(
                    company_id=company_id,
                    data_type=analytics_type,
                    data_source=analytics_source,
                    db_path=db_path,
                )
            except ValueError:
                analytics = None

    return MarketDataQueryResult(
        symbol=resolved_symbol,
        company_id=company_id,
        company_name=company_name,
        data_type=cleaned_type,
        data_source=cleaned_source,
        available_sources=available_sources,
        start_date=cleaned_start,
        end_date=cleaned_end,
        total=len(items),
        items=items,
        analytics=analytics,
    )
