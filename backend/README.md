# MarketMosaic Backend — Financial News Pipeline & API

FastAPI + raw `sqlite3` backend for **MarketMosaic — Indian Financial Intelligence & Misinformation Risk Analysis Platform**.

## Financial News Ingestion Architecture

```text
GNews API v4 (/search, X-Api-Key header)
  └─ app/services/gnews_provider.py      # Isolated HTTP client, parameter validation & JSON parsing
       └─ app/services/news_ingestion.py # Sequential company queries, 1 req/sec pacing & error isolation
            ├─ app/services/news_preprocessing.py  # Pure HTML/whitespace cleaning, URL & UTC ISO-8601 validation
            └─ app/services/news_persistence.py    # URL deduplication & raw sqlite3 transactions (`news_articles`)
                 └─ app/routes/news.py             # FastAPI endpoints (`POST /api/news/ingest`, `GET /api/news`)
```

### Supported Companies (Resolved Dynamically from SQLite)

All 8 seeded NSE-listed issuers (`HDFCBANK`, `ICICIBANK`, `TCS`, `INFY`, `RELIANCE`, `TATAMOTORS`, `ITC`, `SUNPHARMA`) are queried with curated company-specific queries (`COMPANY_SEARCH_QUERIES`). Any additional companies added via `/api/companies` fall back to `"<Company Name>" OR <SYMBOL>`.

### Deduplication & Company Association Strategy

1. Tracked companies are processed sequentially in deterministic `companies.id ASC` order.
2. The first company search that validates a given `article_url` sets the initial `company_id`.
3. Duplicate `article_url` values within a batch or already in `news_articles` are skipped (`total_duplicates_skipped`). Existing non-empty metadata (`headline`, `content`, `publisher`, `published_at`, `company_id`) is preserved and never overwritten with `NULL` or empty values.
4. `published_at` is normalized to UTC (`YYYY-MM-DDTHH:MM:SSZ`) when provided by the source (and kept `NULL` if missing—never replaced with the current time), while `collected_at` records the ingestion timestamp separately.

## Environment & GNews Configuration

1. Copy `.env.example` at the repository root to `.env` (already ignored by `.gitignore`).
2. Add your GNews API key to `.env`:

```dotenv
GNEWS_API_KEY=
```

Never commit `.env`, hardcode keys, or place API keys in URLs or logs. `GNewsProviderClient` passes the credential strictly in the `X-Api-Key` HTTP header.

## GNews Free-Tier Limits & Disclosures

- **Request Limits:** 100 requests/day, **1 request/second**, maximum **10 articles per request** (enforced sequentially with a `1.05s` interval between company queries).
- **12-Hour Delay:** Articles on the standard GNews free plan carry a **12-hour delay** and are **not real-time**.
- **Truncated Content:** Free-tier responses provide headlines, descriptions, and truncated content snippets (up to 250 characters) rather than guaranteed full article bodies. MarketMosaic never scrapes external pages or fabricates missing text.

## Running the Backend

From `MarketMosaic/backend`:

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Swagger UI: `http://127.0.0.1:8000/docs`

## News API Endpoints

### `POST /api/news/ingest`

Triggers an on-demand, rate-limited ingestion run (never invoked automatically on dashboard refresh).

- Optional JSON body:

```json
{
  "symbol": "HDFCBANK",
  "max_articles_per_company": 10,
  "lang": "en",
  "country": "in"
}
```

- Omit `symbol` (or send `{}`) to ingest all tracked companies sequentially.
- Returns `total_fetched`, `total_valid`, `total_rejected`, `total_inserted`, `total_duplicates_skipped`, `total_failed`, and per-company status breakdowns.

### `GET /api/news`

Retrieves persisted articles joined with `companies`.

- Query parameters:
  - `symbol` (optional NSE/BSE ticker, e.g. `HDFCBANK`)
  - `q` (optional case-insensitive search across headline and snippet)
  - `publisher` (optional publisher filter)
  - `limit` (`1..100`, default `20`)
  - `offset` (`>= 0`, default `0`)

## Running Backend Tests

From `MarketMosaic/backend`:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_gnews_provider.py tests/test_news_preprocessing.py tests/test_news_persistence.py tests/test_news_ingestion.py tests/test_news_api.py tests/test_database_and_companies.py tests/test_financial_analytics.py tests/test_market_data_import_api.py tests/test_stock_csv_ingestion.py -v
```

> Note: `tests/test_sentiment_analysis.py` requires `torch` and `transformers`, which are not listed in `backend/requirements.txt` or installed in `backend/.venv`. All news, ingestion, database, CSV, and analytics tests run offline using mocked HTTP responses and temporary SQLite databases.
