"""Provider-independent CSV ingestion service for MarketMosaic stock_data.

Reads OHLCV CSV files, validates schema and financial consistency rules,
verifies company symbols against the `companies` table, and persists records
into `stock_data` using raw `sqlite3` parameterized SQL inside a single
transaction.
"""

import csv
from dataclasses import dataclass, field
from datetime import datetime, timezone
import math
from pathlib import Path
import sqlite3

from app.database import get_connection

REQUIRED_CSV_COLUMNS: frozenset[str] = frozenset(
    {"symbol", "recorded_at", "open", "high", "low", "close", "volume"}
)
VALID_DATA_TYPES: frozenset[str] = frozenset({"live", "delayed", "historical"})

INSERT_STOCK_DATA_SQL = """
INSERT INTO stock_data (
    company_id,
    price,
    open_price,
    high_price,
    low_price,
    close_price,
    volume,
    recorded_at,
    collected_at,
    data_source,
    data_type
) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
ON CONFLICT(company_id, recorded_at, data_source, data_type) DO NOTHING;
"""


@dataclass(frozen=True)
class RejectedRow:
    """Details for a CSV row that failed validation or company lookup."""

    row_number: int
    symbol: str
    reason: str


@dataclass(frozen=True)
class ValidatedStockBar:
    """Normalized, validated OHLCV record ready for SQLite insertion."""

    company_id: int
    open_price: float
    high_price: float
    low_price: float
    close_price: float
    volume: int
    recorded_at: str


@dataclass
class CsvIngestionResult:
    """Summary of a completed CSV ingestion run."""

    total_rows: int = 0
    inserted_count: int = 0
    skipped_count: int = 0
    rejected_count: int = 0
    rejected_rows: list[RejectedRow] = field(default_factory=list)


def _validate_caller_args(
    csv_path: Path,
    data_source: str,
    data_type: str,
) -> tuple[str, str]:
    """Validate file path, data_source, and data_type arguments."""
    if not csv_path.is_file():
        raise FileNotFoundError(f"CSV file not found: {csv_path}")

    cleaned_source = data_source.strip()
    if not cleaned_source:
        raise ValueError("data_source must not be empty.")

    cleaned_type = data_type.strip().lower()
    if cleaned_type not in VALID_DATA_TYPES:
        allowed = ", ".join(sorted(VALID_DATA_TYPES))
        raise ValueError(f"Invalid data_type '{data_type}'. Must be one of: {allowed}.")

    return cleaned_source, cleaned_type


def _parse_positive_float(raw_value: str | None, field_name: str) -> float:
    """Parse a finite, strictly positive floating-point price value."""
    if raw_value is None or not raw_value.strip():
        raise ValueError(f"Missing required numeric field '{field_name}'.")
    try:
        value = float(raw_value.strip())
    except ValueError as exc:
        raise ValueError(
            f"Invalid numeric value for '{field_name}': {raw_value!r}."
        ) from exc

    if not math.isfinite(value) or value <= 0:
        raise ValueError(
            f"Field '{field_name}' must be a finite positive number, got {value}."
        )
    return value


def _parse_non_negative_int(raw_value: str | None, field_name: str) -> int:
    """Parse a non-negative integer volume value."""
    if raw_value is None or not raw_value.strip():
        raise ValueError(f"Missing required integer field '{field_name}'.")
    cleaned = raw_value.strip()
    try:
        value = int(cleaned)
    except ValueError as exc:
        raise ValueError(
            f"Invalid integer value for '{field_name}': {raw_value!r}."
        ) from exc

    if value < 0:
        raise ValueError(
            f"Field '{field_name}' must be non-negative, got {value}."
        )
    return value


def _parse_recorded_at(raw_value: str | None) -> str:
    """Validate an ISO-8601 date or datetime string."""
    if raw_value is None or not raw_value.strip():
        raise ValueError("Missing required field 'recorded_at'.")
    cleaned = raw_value.strip()
    try:
        datetime.fromisoformat(cleaned)
    except ValueError as exc:
        raise ValueError(
            f"Invalid ISO-8601 date/timestamp for 'recorded_at': {raw_value!r}."
        ) from exc
    return cleaned


def _validate_and_normalize_row(
    row: dict[str, str | None],
    company_map: dict[str, int],
) -> ValidatedStockBar:
    """Validate one CSV row and map it to a ValidatedStockBar."""
    raw_symbol = row.get("symbol")
    if raw_symbol is None or not raw_symbol.strip():
        raise ValueError("Missing required field 'symbol'.")
    symbol = raw_symbol.strip().upper()

    company_id = company_map.get(symbol)
    if company_id is None:
        raise ValueError(
            f"Unknown company symbol '{symbol}': not found in companies table."
        )

    recorded_at = _parse_recorded_at(row.get("recorded_at"))
    open_price = _parse_positive_float(row.get("open"), "open")
    high_price = _parse_positive_float(row.get("high"), "high")
    low_price = _parse_positive_float(row.get("low"), "low")
    close_price = _parse_positive_float(row.get("close"), "close")
    volume = _parse_non_negative_int(row.get("volume"), "volume")

    if low_price > high_price:
        raise ValueError(
            f"Inconsistent OHLC values: low ({low_price}) cannot exceed high ({high_price})."
        )
    if not (low_price <= open_price <= high_price):
        raise ValueError(
            f"Inconsistent OHLC values: open ({open_price}) must be between "
            f"low ({low_price}) and high ({high_price})."
        )
    if not (low_price <= close_price <= high_price):
        raise ValueError(
            f"Inconsistent OHLC values: close ({close_price}) must be between "
            f"low ({low_price}) and high ({high_price})."
        )

    return ValidatedStockBar(
        company_id=company_id,
        open_price=open_price,
        high_price=high_price,
        low_price=low_price,
        close_price=close_price,
        volume=volume,
        recorded_at=recorded_at,
    )


def _load_company_symbol_map(cursor: sqlite3.Cursor) -> dict[str, int]:
    """Load a mapping of uppercase company ticker symbol -> company_id."""
    rows = cursor.execute("SELECT id, symbol FROM companies;").fetchall()
    return {str(row["symbol"]).upper(): int(row["id"]) for row in rows}


def ingest_stock_csv(
    csv_path: str | Path,
    data_source: str,
    data_type: str,
    db_path: Path | None = None,
) -> CsvIngestionResult:
    """Import OHLCV stock records from a CSV file into SQLite `stock_data`.

    Validates CSV headers, per-row values, OHLC consistency, and company
    existence. Duplicate observations (matching company_id, recorded_at,
    data_source, data_type) are skipped without failing. All inserts run inside
    a single transaction and roll back on unexpected database errors.
    """
    path = Path(csv_path)
    cleaned_source, cleaned_type = _validate_caller_args(path, data_source, data_type)

    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None:
            raise ValueError("CSV file is empty or missing a header row.")

        normalized_fields = {name.strip() for name in reader.fieldnames if name}
        missing_columns = sorted(REQUIRED_CSV_COLUMNS - normalized_fields)
        if missing_columns:
            raise ValueError(
                f"CSV is missing required columns: {', '.join(missing_columns)}."
            )

        raw_rows = list(reader)

    collected_at = datetime.now(timezone.utc).isoformat()
    result = CsvIngestionResult(total_rows=len(raw_rows))

    conn = get_connection(db_path)
    try:
        cursor = conn.cursor()
        company_map = _load_company_symbol_map(cursor)

        for idx, raw_row in enumerate(raw_rows, start=2):
            normalized_row = {
                (k.strip() if k is not None else ""): v for k, v in raw_row.items()
            }
            symbol_preview = (normalized_row.get("symbol") or "").strip().upper()
            try:
                bar = _validate_and_normalize_row(normalized_row, company_map)
            except ValueError as exc:
                result.rejected_count += 1
                result.rejected_rows.append(
                    RejectedRow(row_number=idx, symbol=symbol_preview, reason=str(exc))
                )
                continue

            cursor.execute(
                INSERT_STOCK_DATA_SQL,
                (
                    bar.company_id,
                    bar.close_price,  # price = close_price for backward compatibility
                    bar.open_price,
                    bar.high_price,
                    bar.low_price,
                    bar.close_price,
                    bar.volume,
                    bar.recorded_at,
                    collected_at,
                    cleaned_source,
                    cleaned_type,
                ),
            )
            if cursor.rowcount == 1:
                result.inserted_count += 1
            else:
                result.skipped_count += 1

        conn.commit()
        return result
    except sqlite3.Error:
        conn.rollback()
        raise
    finally:
        conn.close()
