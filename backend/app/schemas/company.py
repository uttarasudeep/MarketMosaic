"""Pydantic schemas for company API requests and responses."""

from pydantic import BaseModel, Field, field_validator


class CompanyCreate(BaseModel):
    """Request body for adding a new tracked company."""

    name: str = Field(..., min_length=1, max_length=120, examples=["Larsen & Toubro"])
    symbol: str = Field(..., min_length=1, max_length=20, examples=["LT"])
    exchange: str = Field(default="NSE", min_length=2, max_length=10, examples=["NSE"])
    sector: str | None = Field(default=None, max_length=100, examples=["Construction"])

    @field_validator("name", "symbol", "exchange")
    @classmethod
    def strip_non_empty(cls, value: str) -> str:
        """Trim surrounding whitespace and reject blank strings."""
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Field must not be empty or whitespace.")
        return cleaned

    @field_validator("symbol", "exchange")
    @classmethod
    def uppercase_codes(cls, value: str) -> str:
        """Normalize ticker symbols and exchange codes to uppercase."""
        return value.upper()

    @field_validator("sector")
    @classmethod
    def clean_sector(cls, value: str | None) -> str | None:
        """Trim optional sector text and convert blank strings to None."""
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class CompanyResponse(BaseModel):
    """Response representation of a company record."""

    id: int
    name: str
    symbol: str
    exchange: str
    sector: str | None = None
    created_at: str


class CompanyDeleteResponse(BaseModel):
    """Confirmation returned after deleting a company."""

    message: str
    deleted_id: int
