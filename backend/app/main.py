"""FastAPI application entry point for the MarketMosaic backend."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.config import settings
from app.database import init_db
from app.routes.companies import router as companies_router
from app.routes.market_data import router as market_data_router
from app.routes.news import router as news_router
from app.routes.risk import router as risk_router
from app.routes.sentiment import router as sentiment_router

OPENAPI_TAGS = [
    {
        "name": "General",
        "description": "Root metadata and welcome endpoint for MarketMosaic.",
    },
    {
        "name": "Health",
        "description": "Backend service health and environment status.",
    },
    {
        "name": "Companies",
        "description": "Manage tracked NSE/BSE companies stored in SQLite.",
    },
    {
        "name": "Market Data",
        "description": "Upload and import OHLCV market data CSV files into SQLite.",
    },
    {
        "name": "News",
        "description": "Trigger controlled GNews ingestion and retrieve persisted financial news.",
    },
    {
        "name": "Sentiment",
        "description": "Run FinBERT sentiment analysis on persisted articles and query historical results.",
    },
    {
        "name": "Risk",
        "description": "Compute and query explainable misinformation-risk assessments for persisted articles.",
    },
]


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    """Initialize the SQLite database schema and seed companies on startup."""
    init_db()
    yield


app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    description=(
        "Backend API for MarketMosaic, an Indian Financial Intelligence and "
        "Misinformation Risk Analysis Platform. Uses raw sqlite3 SQLite storage "
        "for tracked companies, stock records, news articles, sentiment results, "
        "and risk assessments."
    ),
    openapi_tags=OPENAPI_TAGS,
    debug=settings.debug,
    lifespan=lifespan,
)

app.include_router(companies_router)
app.include_router(market_data_router)
app.include_router(news_router)
app.include_router(sentiment_router)
app.include_router(risk_router)


@app.get(
    "/",
    tags=["General"],
    summary="API welcome message",
    description="Returns the project name and a welcome message.",
)
def read_root() -> dict[str, str]:
    """Return the project name and a welcome message."""
    return {
        "project": settings.app_name,
        "message": f"Welcome to the {settings.app_name} backend API.",
    }


@app.get(
    "/health",
    tags=["Health"],
    summary="Backend health check",
    description="Returns the current backend status, environment, and API version.",
)
def health_check() -> dict[str, str]:
    """Return basic backend health and environment status."""
    return {
        "status": "ok",
        "environment": settings.app_env,
        "version": settings.app_version,
    }
