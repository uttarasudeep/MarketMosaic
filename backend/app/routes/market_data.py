"""API routes for importing market data CSV files into MarketMosaic."""

from pathlib import Path
import sqlite3
import tempfile

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status

from app.config import settings
from app.schemas.market_data import MarketDataImportResponse, RejectedRowResponse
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
