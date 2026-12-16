"""Pydantic schemas for market data CSV import responses."""

from pydantic import BaseModel


class RejectedRowResponse(BaseModel):
    """Details of a single CSV row rejected during validation."""

    row_number: int
    symbol: str
    reason: str


class MarketDataImportResponse(BaseModel):
    """Summary returned after processing an uploaded stock CSV file."""

    inserted_count: int
    skipped_count: int
    rejected_count: int
    rejected_rows: list[RejectedRowResponse]
