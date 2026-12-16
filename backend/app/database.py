"""SQLite database connection, schema initialization, and seed data using raw SQL.

This module intentionally uses Python's built-in `sqlite3` library without an ORM.
"""

from collections.abc import Generator
from pathlib import Path
import sqlite3

from app.config import settings

# Initial 8 NSE-listed Indian companies tracked by MarketMosaic.
INITIAL_COMPANIES: list[tuple[str, str, str, str]] = [
    ("HDFC Bank", "HDFCBANK", "NSE", "Financial Services"),
    ("ICICI Bank", "ICICIBANK", "NSE", "Financial Services"),
    ("TCS", "TCS", "NSE", "Information Technology"),
    ("Infosys", "INFY", "NSE", "Information Technology"),
    ("Reliance Industries", "RELIANCE", "NSE", "Energy"),
    ("Tata Motors", "TATAMOTORS", "NSE", "Automobile and Auto Components"),
    ("ITC", "ITC", "NSE", "Fast Moving Consumer Goods"),
    ("Sun Pharmaceutical Industries", "SUNPHARMA", "NSE", "Healthcare"),
]

CREATE_TABLES_SQL: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS companies (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        symbol TEXT NOT NULL UNIQUE,
        exchange TEXT NOT NULL,
        sector TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );
    """,
    """
    CREATE TABLE IF NOT EXISTS stock_data (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        company_id INTEGER NOT NULL,
        price REAL NOT NULL,
        open_price REAL,
        high_price REAL,
        low_price REAL,
        close_price REAL,
        volume INTEGER,
        recorded_at TIMESTAMP NOT NULL,
        collected_at TIMESTAMP,
        data_source TEXT NOT NULL,
        data_type TEXT NOT NULL CHECK(data_type IN ('live', 'delayed', 'historical')),
        FOREIGN KEY(company_id) REFERENCES companies(id)
    );
    """,
    """
    CREATE TABLE IF NOT EXISTS news_articles (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        company_id INTEGER,
        headline TEXT NOT NULL,
        content TEXT,
        publisher TEXT,
        article_url TEXT NOT NULL UNIQUE,
        published_at TIMESTAMP,
        collected_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY(company_id) REFERENCES companies(id)
    );
    """,
    """
    CREATE TABLE IF NOT EXISTS sentiment_results (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        article_id INTEGER NOT NULL,
        model_name TEXT NOT NULL,
        positive_score REAL,
        negative_score REAL,
        neutral_score REAL,
        predicted_sentiment TEXT,
        analysed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY(article_id) REFERENCES news_articles(id)
    );
    """,
    """
    CREATE TABLE IF NOT EXISTS risk_assessments (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        article_id INTEGER NOT NULL,
        risk_score REAL,
        risk_level TEXT,
        risk_factors TEXT,
        explanation TEXT,
        assessed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY(article_id) REFERENCES news_articles(id)
    );
    """,
)

CREATE_INDEXES_SQL: tuple[str, ...] = (
    "CREATE INDEX IF NOT EXISTS idx_stock_data_company_id ON stock_data(company_id);",
    "CREATE INDEX IF NOT EXISTS idx_stock_data_recorded_at ON stock_data(recorded_at);",
    (
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_stock_data_unique_observation "
        "ON stock_data(company_id, recorded_at, data_source, data_type);"
    ),
    "CREATE INDEX IF NOT EXISTS idx_news_articles_company_id ON news_articles(company_id);",
    "CREATE INDEX IF NOT EXISTS idx_news_articles_published_at ON news_articles(published_at);",
    "CREATE INDEX IF NOT EXISTS idx_sentiment_results_article_id ON sentiment_results(article_id);",
    "CREATE INDEX IF NOT EXISTS idx_risk_assessments_article_id ON risk_assessments(article_id);",
)

STOCK_DATA_MIGRATION_COLUMNS: tuple[tuple[str, str], ...] = (
    ("open_price", "REAL"),
    ("high_price", "REAL"),
    ("low_price", "REAL"),
    ("close_price", "REAL"),
    ("collected_at", "TIMESTAMP"),
)

INSERT_COMPANY_SQL = """
INSERT OR IGNORE INTO companies (name, symbol, exchange, sector)
VALUES (?, ?, ?, ?);
"""


def get_connection(db_path: Path | None = None) -> sqlite3.Connection:
    """Open a SQLite connection with Row factory and foreign-key enforcement."""
    target_path = Path(db_path) if db_path is not None else settings.database_path
    target_path.parent.mkdir(parents=True, exist_ok=True)

    conn = sqlite3.connect(target_path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def get_db() -> Generator[sqlite3.Connection, None, None]:
    """FastAPI dependency that provides a SQLite connection and closes it safely."""
    conn = get_connection()
    try:
        yield conn
    except sqlite3.Error:
        conn.rollback()
        raise
    finally:
        conn.close()


def _migrate_stock_data_table(cursor: sqlite3.Cursor) -> None:
    """Add missing OHLCV and collection timestamp columns to stock_data idempotently."""
    existing_columns = {
        row["name"]
        for row in cursor.execute("PRAGMA table_info(stock_data);").fetchall()
    }
    for column_name, column_type in STOCK_DATA_MIGRATION_COLUMNS:
        if column_name not in existing_columns:
            cursor.execute(
                f"ALTER TABLE stock_data ADD COLUMN {column_name} {column_type};"
            )


def init_db(db_path: Path | None = None) -> None:
    """Create tables, run idempotent migrations, create indexes, and seed companies."""
    conn = get_connection(db_path)
    try:
        cursor = conn.cursor()
        for statement in CREATE_TABLES_SQL:
            cursor.execute(statement)
        _migrate_stock_data_table(cursor)
        for index_statement in CREATE_INDEXES_SQL:
            cursor.execute(index_statement)
        cursor.executemany(INSERT_COMPANY_SQL, INITIAL_COMPANIES)
        conn.commit()
    except sqlite3.Error:
        conn.rollback()
        raise
    finally:
        conn.close()
