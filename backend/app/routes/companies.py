"""API routes for managing tracked companies using raw sqlite3 SQL queries."""

import sqlite3

from fastapi import APIRouter, Depends, HTTPException, status

from app.database import get_db
from app.schemas.company import CompanyCreate, CompanyDeleteResponse, CompanyResponse

router = APIRouter(prefix="/api/companies", tags=["Companies"])


def _row_to_company(row: sqlite3.Row) -> CompanyResponse:
    """Convert a sqlite3.Row from the companies table into a CompanyResponse."""
    return CompanyResponse(
        id=row["id"],
        name=row["name"],
        symbol=row["symbol"],
        exchange=row["exchange"],
        sector=row["sector"],
        created_at=str(row["created_at"]),
    )


@router.get(
    "",
    response_model=list[CompanyResponse],
    summary="List all tracked companies",
    description="Retrieve all companies currently stored in the MarketMosaic SQLite database.",
)
def list_companies(db: sqlite3.Connection = Depends(get_db)) -> list[CompanyResponse]:
    """Return all tracked companies ordered by ID."""
    try:
        rows = db.execute(
            "SELECT id, name, symbol, exchange, sector, created_at "
            "FROM companies ORDER BY id ASC;"
        ).fetchall()
        return [_row_to_company(row) for row in rows]
    except sqlite3.Error as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to retrieve companies from the database.",
        ) from exc


@router.get(
    "/{company_id}",
    response_model=CompanyResponse,
    summary="Get a company by ID",
    description="Retrieve a single tracked company by its numeric database ID.",
)
def get_company(
    company_id: int,
    db: sqlite3.Connection = Depends(get_db),
) -> CompanyResponse:
    """Return a single company or 404 if the ID does not exist."""
    try:
        row = db.execute(
            "SELECT id, name, symbol, exchange, sector, created_at "
            "FROM companies WHERE id = ?;",
            (company_id,),
        ).fetchone()
    except sqlite3.Error as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to retrieve company from the database.",
        ) from exc

    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Company with id {company_id} was not found.",
        )
    return _row_to_company(row)


@router.post(
    "",
    response_model=CompanyResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Add a new company",
    description="Insert a new company into the companies table using parameterized SQL.",
)
def create_company(
    payload: CompanyCreate,
    db: sqlite3.Connection = Depends(get_db),
) -> CompanyResponse:
    """Create a new company record and return the stored row."""
    try:
        cursor = db.execute(
            "INSERT INTO companies (name, symbol, exchange, sector) "
            "VALUES (?, ?, ?, ?);",
            (payload.name, payload.symbol, payload.exchange, payload.sector),
        )
        db.commit()
        new_id = cursor.lastrowid
        row = db.execute(
            "SELECT id, name, symbol, exchange, sector, created_at "
            "FROM companies WHERE id = ?;",
            (new_id,),
        ).fetchone()
        if row is None:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Company was created but could not be reloaded.",
            )
        return _row_to_company(row)
    except sqlite3.IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"A company with symbol '{payload.symbol}' already exists.",
        ) from exc
    except sqlite3.Error as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to create company in the database.",
        ) from exc


@router.delete(
    "/{company_id}",
    response_model=CompanyDeleteResponse,
    summary="Delete a company by ID",
    description=(
        "Delete a company by ID. Fails with 409 Conflict if related stock_data "
        "or news_articles records reference this company."
    ),
)
def delete_company(
    company_id: int,
    db: sqlite3.Connection = Depends(get_db),
) -> CompanyDeleteResponse:
    """Delete a company if it exists and has no dependent child records."""
    try:
        existing = db.execute(
            "SELECT id FROM companies WHERE id = ?;",
            (company_id,),
        ).fetchone()
        if existing is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Company with id {company_id} was not found.",
            )

        db.execute("DELETE FROM companies WHERE id = ?;", (company_id,))
        db.commit()
        return CompanyDeleteResponse(
            message=f"Company with id {company_id} deleted successfully.",
            deleted_id=company_id,
        )
    except sqlite3.IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Cannot delete company {company_id} because related stock or "
                "news records reference it."
            ),
        ) from exc
    except sqlite3.Error as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to delete company from the database.",
        ) from exc
