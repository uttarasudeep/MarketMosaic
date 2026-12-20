# MarketMosaic

**MarketMosaic — Connect the news. Decode the market.**

MarketMosaic is an Indian Financial Intelligence and Misinformation-Risk Analysis Platform built for analysing NSE-listed equities alongside financial news coverage. Financial markets react rapidly to headlines, yet raw price movements alone do not explain shifts in narrative tone, and news headlines alone do not establish whether coverage is reliable or corroborated. MarketMosaic bridges this gap by combining historical OHLCV market data, quantitative financial analytics, controlled financial news ingestion, FinBERT sentiment scoring, and explainable misinformation-risk indicators in a single, auditable research workspace.

> **Analytical Integrity Notice:** FinBERT sentiment scores measure **financial tone** (`positive`, `negative`, `neutral`) in news headlines and snippets—not factual truthfulness. Explainable risk scores are **investigative indicators** derived from available evidence, never definitive misinformation classifications, and sentiment–price divergence alone does not prove misinformation.

---

## Key Features

- **Eight-Company NSE Tracked Universe:** Seeds and manages eight foundational NSE-listed Indian companies (`HDFCBANK`, `ICICIBANK`, `TCS`, `INFY`, `RELIANCE`, `TATAMOTORS`, `ITC`, `SUNPHARMA`) in SQLite (`companies`).
- **Historical OHLCV Ingestion & CSV Import:** Fetches daily historical OHLCV bars from Yahoo Finance's free v8 chart JSON endpoint (`yahoo_finance_chart` / `historical`) using `httpx`, validates OHLC consistency and integer volumes, and deduplicates on `(company_id, recorded_at, data_source, data_type)`. Also supports validated UTF-8 CSV uploads via `POST /api/market-data/import`.
- **Financial Analytics Engine:** Computes latest close, daily price change and return, SMA 5/10/20, daily and annualized volatility (252 trading days), average and relative volume, price-volume regime classification, and Pearson correlation using raw `sqlite3` and IST (`Asia/Kolkata`) date normalization with single-source isolation.
- **Controlled GNews Ingestion & Provenance:** Queries GNews API v4 sequentially with rate-limit pacing, URL deduplication, and explicit 12-hour free-tier delay disclosure (`news_articles`).
- **Hugging Face FinBERT Sentiment Analysis:** Runs lazy, thread-safe CPU-only `ProsusAI/finbert` inference on persisted articles when explicitly triggered, preserving full append-only run history (`sentiment_results`).
- **Explainable Misinformation-Risk Indicators:** Evaluates weighted, evidence-backed risk indicators across available news, sentiment, and market signals, preserving `NULL` scores (`Insufficient Data`) when coverage falls below threshold (`risk_assessments`).
- **Six-Page Streamlit Research Interface:** Provides `Dashboard`, `Stock Explorer`, `News Explorer`, `Sentiment Analysis`, `Misinformation Risk`, and `Reports` pages styled in a consistent Burgundy & Sand editorial theme.
- **Analytical Excel Reporting & Registry Export:** Generates four downloadable OpenPyXL `.xlsx` workbooks (`Combined Company Intelligence`, `Financial Analytics`, `Sentiment Analysis`, `Misinformation Risk`) plus a `Tracked Company Registry` export strictly from persisted database records.

---

## Architecture

```mermaid
flowchart TD
    YF["Yahoo Finance Chart JSON (httpx)"] --> MDI["Market Data Ingestion & Validation"]
    GN["GNews API v4 (httpx)"] --> NI["News Ingestion & Preprocessing"]
    CSV["OHLCV CSV Upload"] --> CSI["CSV Ingestion Service"]

    MDI --> DB["SQLite (backend/data/marketmosaic.db)"]
    NI --> DB
    CSI --> DB

    DB --> FA["Financial Analytics Engine"]
    DB --> FB["FinBERT Sentiment Service"]
    DB --> MR["Misinformation Risk Engine"]

    FA --> API["FastAPI Backend (backend/app/main.py)"]
    FB --> API
    MR --> API
    DB --> API

    API --> UI["Streamlit Frontend (frontend/app.py)"]
    UI --> PL["Interactive Charts (Plotly)"]
    UI --> XL["Analytical Excel Reports (OpenPyXL)"]
```

### SQLite Database Schema (`backend/data/marketmosaic.db`)

All persistence uses Python's built-in `sqlite3` with parameterized raw SQL (no ORM):

| Table | Purpose & Key Relationships |
| :--- | :--- |
| `companies` | Seeded NSE/BSE issuer registry (`id`, `name`, `symbol` unique, `exchange`, `sector`). |
| `stock_data` | OHLCV observations linked to `companies(id)` with unique `(company_id, recorded_at, data_source, data_type)` constraint. |
| `news_articles` | Persisted articles linked to `companies(id)` with unique `article_url`, `publisher`, `published_at`, and `collected_at`. |
| `sentiment_results` | Append-only FinBERT probabilities and `predicted_sentiment` linked to `news_articles(id)`. |
| `risk_assessments` | Append-only explainable risk scores, levels, JSON `risk_factors`, and explanations linked to `news_articles(id)`. |

---

## Technology Stack

| Layer | Technologies Used |
| :--- | :--- |
| **Backend** | Python, FastAPI, Uvicorn, Pydantic, `python-dotenv`, `python-multipart`, `httpx` |
| **Frontend** | Streamlit, `requests` |
| **Machine Learning / NLP** | PyTorch (CPU inference), Hugging Face `transformers` (`ProsusAI/finbert`) |
| **Data & Storage** | SQLite (`sqlite3` + raw SQL), `pandas`, `numpy` |
| **Reporting & Visualisation** | Plotly, OpenPyXL |
| **Testing** | `unittest` (backend), `pytest` & `streamlit.testing.v1.AppTest` (frontend) |

---

## Repository Structure

```text
MarketMosaic/
├── .env.example
├── README.md
├── backend/
│   ├── app/
│   │   ├── config.py
│   │   ├── database.py
│   │   ├── main.py
│   │   ├── routes/          # companies, market_data, news, sentiment, risk
│   │   ├── schemas/         # Pydantic request/response models
│   │   └── services/        # analytics, ingestion, persistence, FinBERT, risk
│   ├── data/                # SQLite database directory (gitignored)
│   ├── scripts/
│   │   └── populate_historical_data.py
│   ├── tests/               # Backend unittest suite
│   └── requirements.txt
└── frontend/
    ├── api/client.py        # FastAPI HTTP client
    ├── assets/styles.css    # Shared Burgundy & Sand editorial CSS
    ├── components/          # cards, charts, layout, navigation
    ├── pages/               # dashboard, stock_explorer, news_explorer, sentiment, risk_analysis, reports
    ├── services/
    │   └── excel_reports.py # OpenPyXL analytical workbook engine
    ├── tests/               # Frontend pytest suite
    ├── app.py
    └── requirements.txt
```

---

## Setup & Execution (PowerShell)

Run all commands below from the **repository root** (`MarketMosaic/`).

### 1. Create and Activate Virtual Environment & Install Dependencies

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
.\.venv\Scripts\python.exe -m pip install -r frontend\requirements.txt
```

> Historical market-data ingestion uses `httpx` directly against Yahoo Finance's chart JSON endpoint—no `yfinance` package is required.

### 2. Configure Environment Variables

Copy `.env.example` to `.env` in the repository root and set your local `GNEWS_API_KEY` (never commit `.env` or expose credentials):

```powershell
Copy-Item .env.example .env
```

Optional frontend environment variables:
- `MARKETMOSAIC_API_URL` (default: `http://127.0.0.1:8000`)
- `MARKETMOSAIC_API_TIMEOUT` (default: `4.0`)

### 3. Database Initialisation

SQLite tables, idempotent migrations, indexes, and the eight seeded NSE companies are created automatically when FastAPI starts (`init_db()` in `backend/app/database.py`) or when running the historical OHLCV population script.

### 4. Populate Historical OHLCV Data

```powershell
.\.venv\Scripts\python.exe backend\scripts\populate_historical_data.py
```

Optional flags: `--symbol TCS`, `--range 1y`, `--delay 0.75`. Re-running is safe and idempotent (`ON CONFLICT ... DO NOTHING`).

> **Ticker Mapping Note (`TATAMOTORS`):** Per NSE Circular `NSE/CML/70875` (effective October 24, 2025), the existing `TATAMOTORS` registry entry maps to **`TMPV.NS`** (*Tata Motors Passenger Vehicles Limited*). **`TMCV.NS`** (*Commercial Vehicles*) is a separately listed entity and is intentionally excluded so historical series are never mixed.

### 5. Start the FastAPI Backend

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --reload-dir backend --app-dir backend
```

- **Health check:** `http://127.0.0.1:8000/health`
- **Interactive OpenAPI docs:** `http://127.0.0.1:8000/docs`

### 6. Start the Streamlit Frontend

In a second terminal from the repository root:

```powershell
.\.venv\Scripts\python.exe -m streamlit run frontend\app.py
```

---

## API Reference

| Domain | Method & Endpoint | Description |
| :--- | :--- | :--- |
| **Health** | `GET /health` | Backend status, environment, and API version. |
| **Companies** | `GET /api/companies` | List all tracked NSE/BSE companies. |
| **Companies** | `POST /api/companies`, `GET/DELETE /api/companies/{id}` | Register, inspect, or delete a company. |
| **Market Data** | `GET /api/market-data` | Chronological OHLCV bars filtered by `symbol`, `start_date`, `end_date`, `data_type`, `data_source`, with optional `include_analytics`. |
| **Market Data** | `POST /api/market-data/import` | Upload and validate UTF-8 OHLCV CSV files (max 5 MB). |
| **News** | `GET /api/news` | Paginated persisted articles with `symbol`, `q`, and `publisher` filters. |
| **News** | `POST /api/news/ingest` | Controlled, rate-limited GNews v4 ingestion into `news_articles`. |
| **Sentiment** | `POST /api/sentiment/analyse/{article_id}` | Run FinBERT on a persisted article and append a row to `sentiment_results`. |
| **Sentiment** | `GET /api/sentiment/article/{article_id}/history`, `GET /api/sentiment` | Per-article history and paginated sentiment records. |
| **Risk** | `POST /api/risk/analyse/{article_id}` | Evaluate explainable misinformation-risk indicators and append to `risk_assessments`. |
| **Risk** | `GET /api/risk/article/{article_id}`, `GET /api/risk` | Per-article risk history and paginated risk assessments. |

---

## Analytical Excel Reports

On the **Reports** page, select a **Company**, **Reporting Period** (`5`, `10`, or `20` days; default `20`), and **Report Type**:

| Report Type | Included Sheets |
| :--- | :--- |
| **Combined Company Intelligence** *(default)* | `Executive Summary`, `News Articles`, `Sentiment Analysis`, `Risk Assessment`, `Market Performance`, `Methodology and Data Coverage` |
| **Financial Analytics** | `Executive Summary`, `Market Performance`, `Methodology and Data Coverage` |
| **Sentiment Analysis** | `Executive Summary`, `News Articles`, `Sentiment Analysis`, `Methodology and Data Coverage` |
| **Misinformation Risk** | `Executive Summary`, `News Articles`, `Risk Assessment`, `Methodology and Data Coverage` |

A separate **Tracked Company Registry** `.xlsx` export is also available on the same page.

**Report generation guarantees:**
- Reads **persisted database records only**—never triggers FinBERT inference or risk-engine execution during export.
- Deduplicates news by article ID and filters strictly by `published_at`.
- Selects the newest sentiment/risk assessment per distinct article and keeps missing values blank/labeled (never `0`).
- Neutralizes Excel formula-injection characters across all dynamic text cells and restricts clickable hyperlinks to `http://` / `https://` URLs.

---

## Testing & Demonstration

### Automated Tests

- **Backend tests (`unittest`):**
  ```powershell
  .\.venv\Scripts\python.exe -m unittest discover -s backend/tests -v
  ```
- **Frontend tests (`pytest`):**
  ```powershell
  .\.venv\Scripts\python.exe -m pytest frontend/tests/ -v
  ```
- **Git whitespace check:**
  ```powershell
  git diff --check
  ```

### Demonstration Walkthrough

1. **Dashboard:** Verify backend online status, tracked company universe, live telemetry counts, Coverage Readiness card, and Recent News Activity grid.
2. **Stock Explorer:** Select each tracked company (including `TATAMOTORS` showing the `TMPV.NS` circular note), switch horizon presets (`1M`/`3M`/`6M`/`1Y`/`Custom`), and inspect OHLCV KPIs, closing-price/volume charts, scalar SMA reference lines, and backend analytics.
3. **News Explorer:** Filter persisted articles by company, keyword, publisher, or date, and verify source links and the 12-hour GNews delay disclosure.
4. **Sentiment Analysis:** Filter by company, select a persisted article, inspect stored analysis history, and optionally trigger **Analyse with FinBERT** (CPU inference).
5. **Misinformation Risk:** Select an article, inspect factor-level scores, weights, evidence, and explanations, and verify that insufficient coverage preserves `Not available` rather than coercing to `0`.
6. **Reports:** Generate a `Combined Company Intelligence` `.xlsx` workbook, open it in Excel or LibreOffice to inspect all six sheets, formatting, hyperlinks, and interpretation warnings, and verify the Tracked Company Registry export.

---

## Known Limitations & Analytical Integrity

- **Historical Market Data:** Yahoo Finance chart data (`yahoo_finance_chart`) consists of historical daily OHLCV bars and is not guaranteed live market data.
- **GNews Free-Tier Scope:** GNews free-tier ingestion enforces a 12-hour article delay, 100 requests/day, 1 request/second, up to 10 articles/request, and snippet-length content rather than guaranteed full article bodies.
- **FinBERT Scope:** FinBERT inputs are truncated at `512` tokens and measure financial tone (`positive`, `neutral`, `negative`), not factual truth.
- **Risk Indicator Scope:** Risk scores are explainable indicators based on available signals, not definitive misinformation classifications.
- **SMA Visualisation:** The backend `financial_analytics` service returns latest scalar `sma_5`, `sma_10`, and `sma_20` values, which Stock Explorer plots as dashed horizontal reference lines (`latest`) rather than recomputing rolling series in the frontend.
- **Excel Analytics Window:** `Executive Summary` and `Market Performance` display backend full-series single-source analytics alongside window-filtered OHLCV bars, explicitly labeled as full-series analytics.
- **Sentiment Trend Axis:** Because `GET /api/sentiment` does not currently include article `published_at`, the Sentiment Analysis page trend chart groups mean polarity by `analysed_at` date.

---

## Authors & Contributors

- **Miruthika Prabakaran**
- **Uttara Sudeep**
