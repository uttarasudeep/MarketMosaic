"""API routes for importing market data CSV files into MarketMosaic."""

from pathlib import Path
import sqlite3
import tempfile

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status

from app.config import settings
from app.schemas.market_data import (
    CompanyAnalyticsResponse,
    MarketDataImportResponse,
    MarketDataListResponse,
    PriceMetricsResponse,
    PriceVolumeAnalysisResponse,
    RejectedRowResponse,
    StockObservationResponse,
    VolatilityMetricsResponse,
    VolumeMetricsResponse,
)
from app.services.financial_analytics import CompanyAnalyticsSummary
from app.services.market_data_query import query_market_data
from app.services.stock_csv_ingestion import VALID_DATA_TYPES, ingest_stock_csv

MAX_UPLOAD_BYTES = 5 * 1024 * 1024  # 5 MB
CHUNK_SIZE_BYTES = 64 * 1024  # 64 KB
ALLOWED_CONTENT_TYPES = frozenset(
    {
        "",
        "text/csv",
        "application/csv",
        "application/vnd.ms-excel",
        "text/plain",
        "application/octet-stream",
    }
)

router = APIRouter(prefix="/api/market-data", tags=["Market Data"])


def get_database_path() -> Path:
    """Return the configured SQLite database path."""
    return settings.database_path


def _validate_upload_metadata(
    file: UploadFile,
    data_source: str,
    data_type: str,
) -> tuple[str, str]:
    """Validate upload extension, content type, data_source, and data_type."""
    filename = file.filename or ""
    if Path(filename).suffix.lower() != ".csv":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid file type. Only .csv files are supported.",
        )

    content_type = (file.content_type or "").split(";")[0].strip().lower()
    if content_type not in ALLOWED_CONTENT_TYPES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid content type. Expected a CSV file.",
        )

    cleaned_source = data_source.strip()
    if not cleaned_source:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="data_source must not be empty.",
        )

    cleaned_type = data_type.strip().lower()
    if cleaned_type not in VALID_DATA_TYPES:
        allowed = ", ".join(sorted(VALID_DATA_TYPES))
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid data_type '{data_type}'. Must be one of: {allowed}.",
        )

    return cleaned_source, cleaned_type


async def _save_upload_to_temp_csv(file: UploadFile) -> Path:
    """Stream an UploadFile to a generated temporary .csv file, enforcing 5 MB limit."""
    temp_path: Path | None = None
    total_bytes = 0
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            suffix=".csv",
            prefix="marketmosaic_upload_",
            delete=False,
        ) as temp_file:
            temp_path = Path(temp_file.name)
            while True:
                chunk = await file.read(CHUNK_SIZE_BYTES)
                if not chunk:
                    break
                total_bytes += len(chunk)
                if total_bytes > MAX_UPLOAD_BYTES:
                    raise HTTPException(
                        status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                        detail="Uploaded CSV file exceeds the maximum allowed size of 5 MB.",
                    )
                if b"\x00" in chunk:
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail="Uploaded file appears to be binary rather than a CSV text file.",
                    )
                temp_file.write(chunk)

        if total_bytes == 0:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Uploaded CSV file is empty.",
            )
        return temp_path
    except Exception:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)
        raise


def _to_analytics_response(summary: CompanyAnalyticsSummary) -> CompanyAnalyticsResponse:
    """Convert a CompanyAnalyticsSummary dataclass to its Pydantic response schema."""
    return CompanyAnalyticsResponse(
        company_id=summary.company_id,
        data_type=summary.data_type,
        data_source=summary.data_source,
        observation_count=summary.observation_count,
        valid_price_count=summary.valid_price_count,
        duplicate_dates_skipped=summary.duplicate_dates_skipped,
        latest_recorded_at=summary.latest_recorded_at,
        price_metrics=PriceMetricsResponse(
            latest_close_price=summary.price_metrics.latest_close_price,
            previous_close_price=summary.price_metrics.previous_close_price,
            daily_price_change=summary.price_metrics.daily_price_change,
            daily_return_pct=summary.price_metrics.daily_return_pct,
            sma_5=summary.price_metrics.sma_5,
            sma_10=summary.price_metrics.sma_10,
            sma_20=summary.price_metrics.sma_20,
        ),
        volatility_metrics=VolatilityMetricsResponse(
            daily_volatility=summary.volatility_metrics.daily_volatility,
            annualized_volatility=summary.volatility_metrics.annualized_volatility,
            return_count=summary.volatility_metrics.return_count,
            trading_days_assumption=summary.volatility_metrics.trading_days_assumption,
        ),
        volume_metrics=VolumeMetricsResponse(
            latest_volume=summary.volume_metrics.latest_volume,
            average_volume=summary.volume_metrics.average_volume,
            previous_20_avg_volume=summary.volume_metrics.previous_20_avg_volume,
            relative_volume=summary.volume_metrics.relative_volume,
            volume_change=summary.volume_metrics.volume_change,
            volume_change_pct=summary.volume_metrics.volume_change_pct,
            valid_volume_count=summary.volume_metrics.valid_volume_count,
        ),
        price_volume_analysis=PriceVolumeAnalysisResponse(
            classification=summary.price_volume_analysis.classification,
            elevated_volume_threshold=summary.price_volume_analysis.elevated_volume_threshold,
            pearson_correlation=summary.price_volume_analysis.pearson_correlation,
            paired_observation_count=summary.price_volume_analysis.paired_observation_count,
            note=summary.price_volume_analysis.note,
        ),
    )


@router.get(
    "",
    response_model=MarketDataListResponse,
    status_code=status.HTTP_200_OK,
    summary="Retrieve persisted OHLCV market data",
    description=(
        "Query persisted OHLCV observations from SQLite stock_data in chronological "
        "order, filtered by company symbol, YYYY-MM-DD date range, data_type, and "
        "data_source. When a single company and single source resolve, includes "
        "analytics computed by the existing financial_analytics service over that "
        "company's full persisted series for the resolved data_type and data_source."
    ),
)
def get_market_data(
    symbol: str | None = Query(
        default=None,
        description="Optional NSE/BSE company ticker symbol (e.g. TCS, HDFCBANK).",
    ),
    start_date: str | None = Query(
        default=None,
        description="Optional inclusive start date in YYYY-MM-DD format.",
    ),
    end_date: str | None = Query(
        default=None,
        description="Optional inclusive end date in YYYY-MM-DD format.",
    ),
    data_type: str | None = Query(
        default=None,
        description="Optional timeliness tier: historical, delayed, or live.",
    ),
    data_source: str | None = Query(
        default=None,
        description="Optional data source provenance filter (e.g. yahoo_finance_chart).",
    ),
    include_analytics: bool = Query(
        default=True,
        description="Include financial analytics summary when a single company and source resolve.",
    ),
    db_path: Path = Depends(get_database_path),
) -> MarketDataListResponse:
    """Return persisted OHLCV records and optional financial analytics."""
    try:
        result = query_market_data(
            db_path=db_path,
            symbol=symbol,
            start_date=start_date,
            end_date=end_date,
            data_type=data_type,
            data_source=data_source,
            include_analytics=include_analytics,
        )
    except LookupError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    except sqlite3.Error as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="A database error occurred while querying market data.",
        ) from exc

    return MarketDataListResponse(
        symbol=result.symbol,
        company_id=result.company_id,
        company_name=result.company_name,
        data_type=result.data_type,
        data_source=result.data_source,
        available_sources=list(result.available_sources),
        start_date=result.start_date,
        end_date=result.end_date,
        total=result.total,
        items=[
            StockObservationResponse(
                id=item.id,
                company_id=item.company_id,
                symbol=item.symbol,
                company_name=item.company_name,
                price=item.price,
                open_price=item.open_price,
                high_price=item.high_price,
                low_price=item.low_price,
                close_price=item.close_price,
                volume=item.volume,
                recorded_at=item.recorded_at,
                collected_at=item.collected_at,
                data_source=item.data_source,
                data_type=item.data_type,
            )
            for item in result.items
        ],
        analytics=(
            _to_analytics_response(result.analytics)
            if result.analytics is not None
            else None
        ),
    )


@router.post(
    "/import",
    response_model=MarketDataImportResponse,
    status_code=status.HTTP_200_OK,
    summary="Import OHLCV stock data from CSV",
    description=(
        "Upload a UTF-8 CSV file containing OHLCV columns "
        "(symbol, recorded_at, open, high, low, close, volume) along with "
        "data_source and data_type ('live', 'delayed', or 'historical'). "
        "Maximum file size is 5 MB."
    ),
)
async def import_market_data_csv(
    file: UploadFile = File(..., description="CSV file containing OHLCV stock records."),
    data_source: str = Form(..., description="Origin of the market data (e.g. yfinance)."),
    data_type: str = Form(
        ..., description="Timeliness classification: live, delayed, or historical."
    ),
    db_path: Path = Depends(get_database_path),
) -> MarketDataImportResponse:
    """Validate an uploaded CSV file, ingest it into SQLite, and clean up temp storage."""
    cleaned_source, cleaned_type = _validate_upload_metadata(file, data_source, data_type)
    temp_path = await _save_upload_to_temp_csv(file)

    try:
        result = ingest_stock_csv(
            csv_path=temp_path,
            data_source=cleaned_source,
            data_type=cleaned_type,
            db_path=db_path,
        )
        return MarketDataImportResponse(
            inserted_count=result.inserted_count,
            skipped_count=result.skipped_count,
            rejected_count=result.rejected_count,
            rejected_rows=[
                RejectedRowResponse(
                    row_number=row.row_number,
                    symbol=row.symbol,
                    reason=row.reason,
                )
                for row in result.rejected_rows
            ],
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    except UnicodeDecodeError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file must be a valid UTF-8 encoded CSV.",
        ) from exc
    except sqlite3.Error as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="A database error occurred while importing market data.",
        ) from exc
    finally:
        temp_path.unlink(missing_ok=True)
        await file.close()
