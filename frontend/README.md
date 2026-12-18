# MarketMosaic Frontend

Streamlit-based institutional research interface for **MarketMosaic — Indian Financial Intelligence & Misinformation Risk Analysis Platform**.

## Architecture

```text
frontend/
├── .streamlit/config.toml   # Light Warm Sand & Deep Burgundy base theme
├── app.py                   # Entrypoint, backend context loader, page router
├── config.py                # API URL, palette hex tokens, typography, reference universe
├── requirements.txt         # Frontend & test Python dependencies
├── api/
│   ├── __init__.py
│   └── client.py            # Resilient Requests client for FastAPI routes
├── assets/
│   └── styles.css           # Editorial CSS tokens, sidebar shell, tables, empty states
├── components/
│   ├── __init__.py
│   ├── cards.py             # KPI strips, company dossiers, tables, empty states
│   ├── charts.py            # Editorial Plotly themes and prepared chart canvases
│   ├── layout.py            # CSS injection, page/section headers, notices
│   └── navigation.py        # Deep Burgundy sidebar navigation and telemetry
├── pages/
│   ├── __init__.py
│   ├── dashboard.py         # Market Overview & tracked NSE companies
│   ├── stock_explorer.py    # Company dossier, OHLCV empty state & CSV import form
│   ├── news_explorer.py     # Editorial news filter & empty state
│   ├── sentiment.py         # FinBERT sentiment analysis & historical analytics
│   ├── risk_analysis.py     # Explainable misinformation-risk framework
│   └── reports.py           # Analytical report suite & OpenPyXL registry export
└── tests/
    ├── __init__.py
    ├── test_api_client.py
    ├── test_frontend_components.py
    └── test_sentiment_page.py
```

## Dependencies

Defined in `frontend/requirements.txt`:

- `streamlit>=1.40.0,<2.0.0`
- `pandas>=2.2.0,<3.0.0`
- `numpy>=1.26.0,<3.0.0`
- `plotly>=5.24.0,<8.0.0`
- `requests>=2.32.0,<3.0.0`
- `openpyxl>=3.1.5,<4.0.0`
- `pytest>=8.0.0,<9.0.0`

> Backend and frontend run in **separate virtual environments and separate terminals**. Never install backend packages into the frontend virtual environment.

## Setup & Run Instructions

### Terminal 1 — Start the FastAPI Backend (`backend/.venv`)

From `MarketMosaic/backend`:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install "fastapi>=0.115.0,<1.0.0" "uvicorn[standard]>=0.32.0,<1.0.0" "pydantic>=2.10.0,<3.0.0" "python-dotenv>=1.0.1,<2.0.0" "python-multipart>=0.0.12,<1.0.0" pytest httpx
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

> Note: `backend/requirements.txt` contains `httpx2` (likely a typo for `httpx`). Install the verified backend packages above rather than modifying `backend/requirements.txt` unless approved by Developer A.

### Terminal 2 — Start the Streamlit Frontend

From `MarketMosaic/`:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r frontend\requirements.txt
.\.venv\Scripts\python.exe -m streamlit run frontend\app.py
```

Or from `MarketMosaic/frontend`:

```powershell
..\.venv\Scripts\python.exe -m streamlit run app.py
```

Optional environment variables:

- `MARKETMOSAIC_API_URL` (default: `http://127.0.0.1:8000`)
- `MARKETMOSAIC_API_TIMEOUT` (default: `4.0`)

## Running Frontend Tests

From `MarketMosaic/frontend`:

```powershell
..\.venv\Scripts\python.exe -m pytest tests -v
```

## Implemented vs. Pending Features

### Currently Implemented

- Deep Burgundy (`#512C35`) & Warm Sand (`#F2EEE7`) editorial UI with `Cormorant Garamond`, `Manrope`, and `IBM Plex Mono`.
- Six-page navigation shell (`Dashboard`, `Stock Explorer`, `News Explorer`, `Sentiment Analysis`, `Misinformation Risk`, `Reports`).
- Live integration with `GET /health`, `GET /api/companies`, `GET /api/news`, `POST /api/news/ingest`, and `/api/sentiment` endpoints (plus offline 8-company reference fallback when the backend is unavailable).
- Interactive `Sentiment Analysis` page wired to `POST /api/sentiment/analyse/{article_id}`, `GET /api/sentiment/article/{article_id}/history`, and `GET /api/sentiment`, with KPIs, distribution/trend charts, and stored results table.
- Editorial `News Explorer` displaying persisted articles with company filter, headline/snippet search, publisher filter, pagination, clickable source links, and explicit 12-hour delay disclosure.
- Dynamic company selector and issuer dossier on `Stock Explorer`.
- Live OHLCV CSV ingestion form wired to `POST /api/market-data/import`.
- Live OpenPyXL `.xlsx` export of the verified tracked company registry on `Reports`.

### Pending Backend Integration (Explicit Empty States Only)

- Historical OHLCV retrieval (`GET` stock time-series for price/volume charts and OHLCV metrics).
- Explainable misinformation-risk assessment (`risk_assessments`).
- Analytical Excel report suites (`Financial Analytics`, `News Sentiment`, `Misinformation Risk` remain disabled until backend datasets exist).
