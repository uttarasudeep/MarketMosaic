"""Application configuration loaded from environment variables via python-dotenv."""

import os
from pathlib import Path

from dotenv import load_dotenv
from pydantic import BaseModel, Field

# Resolve repository and backend root directories.
BACKEND_DIR = Path(__file__).resolve().parents[1]
ROOT_DIR = BACKEND_DIR.parent
load_dotenv(ROOT_DIR / ".env")


def _parse_bool(value: str | None, default: bool = False) -> bool:
    """Convert common string boolean values from env vars into a Python bool."""
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _resolve_database_path(raw_path: str | None) -> Path:
    """Resolve the SQLite database path relative to the repository root."""
    configured = Path(raw_path) if raw_path else Path("backend/data/marketmosaic.db")
    if configured.is_absolute():
        return configured
    return (ROOT_DIR / configured).resolve()


def _clean_optional_secret(value: str | None) -> str | None:
    """Trim optional secret strings and convert blank values to None."""
    if value is None:
        return None
    cleaned = value.strip()
    return cleaned or None


class Settings(BaseModel):
    """Typed configuration container for the MarketMosaic backend."""

    app_name: str = os.getenv("APP_NAME", "MarketMosaic")
    app_env: str = os.getenv("APP_ENV", "development")
    app_version: str = os.getenv("APP_VERSION", "0.1.0")
    debug: bool = _parse_bool(os.getenv("DEBUG"), default=True)
    host: str = os.getenv("HOST", "127.0.0.1")
    port: int = int(os.getenv("PORT", "8000"))
    database_path: Path = _resolve_database_path(os.getenv("DATABASE_PATH"))
    gnews_api_key: str | None = Field(
        default_factory=lambda: _clean_optional_secret(os.getenv("GNEWS_API_KEY")),
        repr=False,
        exclude=True,
    )


settings = Settings()
