"""Pydantic schemas for market data CSV import and retrieval endpoints."""

from pydantic import BaseModel, Field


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


class StockObservationResponse(BaseModel):
    """Single persisted OHLCV market-data observation joined with company metadata."""

    id: int = Field(..., ge=1)
    company_id: int = Field(..., ge=1)
    symbol: str
    company_name: str
    price: float
    open_price: float | None = None
    high_price: float | None = None
    low_price: float | None = None
    close_price: float | None = None
    volume: int | None = None
    recorded_at: str
    collected_at: str | None = None
    data_source: str
    data_type: str


class PriceMetricsResponse(BaseModel):
    """Price change, return percentage, and SMA 5/10/20 metrics."""

    latest_close_price: float | None = None
    previous_close_price: float | None = None
    daily_price_change: float | None = None
    daily_return_pct: float | None = None
    sma_5: float | None = None
    sma_10: float | None = None
    sma_20: float | None = None


class VolatilityMetricsResponse(BaseModel):
    """Historical sample volatility metrics (252 trading days/year)."""

    daily_volatility: float | None = None
    annualized_volatility: float | None = None
    return_count: int = Field(..., ge=0)
    trading_days_assumption: int = Field(..., ge=1)


class VolumeMetricsResponse(BaseModel):
    """Trading volume summary and relative-volume baseline metrics."""

    latest_volume: int | None = None
    average_volume: float | None = None
    previous_20_avg_volume: float | None = None
    relative_volume: float | None = None
    volume_change: int | None = None
    volume_change_pct: float | None = None
    valid_volume_count: int = Field(..., ge=0)


class PriceVolumeAnalysisResponse(BaseModel):
    """Price-volume regime classification and Pearson correlation summary."""

    classification: str
    elevated_volume_threshold: float
    pearson_correlation: float | None = None
    paired_observation_count: int = Field(..., ge=0)
    note: str


class CompanyAnalyticsResponse(BaseModel):
    """Analytics summary computed by `app.services.financial_analytics`."""

    company_id: int = Field(..., ge=1)
    data_type: str
    data_source: str | None = None
    observation_count: int = Field(..., ge=0)
    valid_price_count: int = Field(..., ge=0)
    duplicate_dates_skipped: int = Field(..., ge=0)
    latest_recorded_at: str | None = None
    price_metrics: PriceMetricsResponse
    volatility_metrics: VolatilityMetricsResponse
    volume_metrics: VolumeMetricsResponse
    price_volume_analysis: PriceVolumeAnalysisResponse


class MarketDataListResponse(BaseModel):
    """Chronological OHLCV observations with optional analytics for a single company."""

    symbol: str | None = None
    company_id: int | None = None
    company_name: str | None = None
    data_type: str | None = None
    data_source: str | None = None
    available_sources: list[str]
    start_date: str | None = None
    end_date: str | None = None
    total: int = Field(..., ge=0)
    items: list[StockObservationResponse]
    analytics: CompanyAnalyticsResponse | None = None
