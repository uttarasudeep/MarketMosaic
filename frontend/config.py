"""Centralized configuration and design tokens for the MarketMosaic frontend."""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path

FRONTEND_DIR = Path(__file__).resolve().parent
ASSETS_DIR = FRONTEND_DIR / "assets"
STYLES_PATH = ASSETS_DIR / "styles.css"

APP_NAME = "MarketMosaic"
APP_WORDMARK = "MARKETMOSAIC"
APP_TAGLINE = "Connect the news. Decode the market."
APP_SUBTITLE = "Indian Financial Intelligence & Misinformation Risk Analysis Platform"

API_BASE_URL = os.getenv("MARKETMOSAIC_API_URL", "http://127.0.0.1:8000").rstrip("/")
API_TIMEOUT_SECONDS = float(os.getenv("MARKETMOSAIC_API_TIMEOUT", "4.0"))

# Strict MarketMosaic Design System Colour Palette
COLORS: dict[str, str] = {
    "warm_sand": "#F2EEE7",
    "soft_ivory": "#FBF9F5",
    "deep_burgundy": "#512C35",
    "dusty_wine": "#854C54",
    "antique_gold": "#B99B70",
    "stone": "#DED5C9",
    "espresso": "#292522",
    "muted_taupe": "#82766D",
    "muted_green": "#387653",
    "muted_red": "#B44E50",
}

FONTS: dict[str, str] = {
    "display": "'Cormorant Garamond', Georgia, 'Times New Roman', serif",
    "sans": "'Manrope', 'Segoe UI', system-ui, -apple-system, sans-serif",
    "mono": "'IBM Plex Mono', 'Consolas', 'Courier New', monospace",
}


@dataclass(frozen=True)
class NavItem:
    """Definition for a primary application navigation entry."""

    key: str
    title: str
    subtitle: str
    glyph: str


NAV_ITEMS: tuple[NavItem, ...] = (
    NavItem(
        key="dashboard",
        title="Dashboard",
        subtitle="Market overview & tracked universe",
        glyph="◈",
    ),
    NavItem(
        key="stock_explorer",
        title="Stock Explorer",
        subtitle="OHLCV price, volume & CSV ingestion",
        glyph="◷",
    ),
    NavItem(
        key="news_explorer",
        title="News Explorer",
        subtitle="Editorial financial news feed",
        glyph="▤",
    ),
    NavItem(
        key="sentiment",
        title="Sentiment Analysis",
        subtitle="FinBERT sentiment & trend analytics",
        glyph="◔",
    ),
    NavItem(
        key="risk_analysis",
        title="Misinformation Risk",
        subtitle="Explainable signal & provenance review",
        glyph="⚑",
    ),
    NavItem(
        key="reports",
        title="Reports",
        subtitle="Institutional Excel & research exports",
        glyph="◫",
    ),
)

# Reference fallback list matching the 8 NSE companies seeded in SQLite by the backend.
# Displayed only with an explicit offline-fallback notice when the backend is unreachable.
REFERENCE_COMPANIES: tuple[dict[str, str | int], ...] = (
    {
        "id": 1,
        "name": "HDFC Bank",
        "symbol": "HDFCBANK",
        "exchange": "NSE",
        "sector": "Financial Services",
    },
    {
        "id": 2,
        "name": "ICICI Bank",
        "symbol": "ICICIBANK",
        "exchange": "NSE",
        "sector": "Financial Services",
    },
    {
        "id": 3,
        "name": "TCS",
        "symbol": "TCS",
        "exchange": "NSE",
        "sector": "Information Technology",
    },
    {
        "id": 4,
        "name": "Infosys",
        "symbol": "INFY",
        "exchange": "NSE",
        "sector": "Information Technology",
    },
    {
        "id": 5,
        "name": "Reliance Industries",
        "symbol": "RELIANCE",
        "exchange": "NSE",
        "sector": "Energy",
    },
    {
        "id": 6,
        "name": "Tata Motors",
        "symbol": "TATAMOTORS",
        "exchange": "NSE",
        "sector": "Automobile and Auto Components",
    },
    {
        "id": 7,
        "name": "ITC",
        "symbol": "ITC",
        "exchange": "NSE",
        "sector": "Fast Moving Consumer Goods",
    },
    {
        "id": 8,
        "name": "Sun Pharmaceutical Industries",
        "symbol": "SUNPHARMA",
        "exchange": "NSE",
        "sector": "Healthcare",
    },
)

