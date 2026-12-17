"""FastAPI route modules package."""

from app.routes.companies import router as companies_router
from app.routes.market_data import router as market_data_router
from app.routes.news import router as news_router

__all__ = ["companies_router", "market_data_router", "news_router"]
