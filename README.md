# MarketMosaic

**MarketMosaic** is an Indian Financial Intelligence and Misinformation-Risk Analysis Platform built with FastAPI, SQLite (`sqlite3` + raw SQL), Hugging Face FinBERT (`ProsusAI/finbert`), Plotly, and Streamlit.

> **Analytical Integrity Notice:** FinBERT sentiment scores measure **financial tone** (`positive`, `negative`, `neutral`) in news headlines and snippets. Sentiment scores are **not** truthfulness probabilities, and sentiment–price divergence is an **investigative signal**, never standalone proof of misinformation.

---

## Architecture

```text
News Ingestion (GNews v4)
        │
        ▼
SQLite (backend/data/marketmosaic.db)
  ├── companies
  ├── stock_data
  ├── news_articles
  ├── sentiment_results
  └── risk_assessments (schema ready)
        │
        ├──► FinBERT Inference (backend/app/services/sentiment_analysis.py)
        │           │
        │           ▼
        │    Sentiment Persistence (backend/app/services/sentiment_persistence.py)
        │           │
        ▼           ▼
FastAPI Backend (backend/app/main.py)
        │
        ▼
Streamlit Frontend (frontend/app.py)
```

---

## FinBERT Sentiment Integration

- **Model:** `ProsusAI/finbert` via `transformers` (`AutoTokenizer`, `AutoModelForSequenceClassification`) and CPU-only PyTorch (`model.to("cpu")`, `model.eval()`, `torch.inference_mode()`).
- **Lazy & Thread-Safe Loading:** Model weights are not loaded at import or server startup; `FinBERTSentimentAnalyzer` loads and caches the tokenizer/model on first inference behind a per-instance `threading.Lock`.
- **Label Mapping:** Scores are mapped dynamically from `model.config.id2label` (validated for `positive`, `negative`, `neutral`, unique indices, and `num_labels`), and stored unrounded.
- **Workflow:**
  1. User selects a company scope and a persisted news article in the Streamlit **Sentiment Analysis** page.
  2. Clicking **Analyse with FinBERT** sends `POST /api/sentiment/analyse/{article_id}`.
  3. The backend loads `headline` and `content` from `news_articles`, runs FinBERT inference, and appends a new row to `sentiment_results`.
  4. The frontend refreshes the article's analysis history, KPIs, distribution/trend charts, and stored results table. Inference never runs automatically on Streamlit reruns.

---

## Sentiment API Endpoints

| Method | Path | Description |
| :--- | :--- | :--- |
| `POST` | `/api/sentiment/analyse/{article_id}` | Run FinBERT on a persisted article, insert a new `sentiment_results` row, and return `SentimentResultResponse`. |
| `GET` | `/api/sentiment/article/{article_id}/history` | Retrieve all persisted analyses for `article_id`, ordered newest first (`analysed_at DESC, id DESC`). |
| `GET` | `/api/sentiment` | List paginated sentiment records joined with `news_articles` and `companies` (`?symbol=...&limit=20&offset=0`). |

---

## Database Persistence (`sentiment_results`)

Every analysis inserts a new row into `sentiment_results` (preserving full history without overwriting prior runs):

- `id` (`INTEGER PRIMARY KEY AUTOINCREMENT`)
- `article_id` (`INTEGER NOT NULL`, `FOREIGN KEY(article_id) REFERENCES news_articles(id)`)
- `model_name` (`TEXT NOT NULL`)
- `positive_score`, `negative_score`, `neutral_score` (`REAL`)
- `predicted_sentiment` (`TEXT`)
- `analysed_at` (`TIMESTAMP DEFAULT CURRENT_TIMESTAMP`)

---

## Setup & Running Locally

### 1. Environment Configuration

Copy `.env.example` to `.env` in the repository root and configure values as needed (never commit `.env`):

```powershell
Copy-Item .env.example .env
```

### 2. Install Dependencies

Using the project virtual environment (`.venv`):

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
.\.venv\Scripts\python.exe -m pip install -r frontend\requirements.txt
```

### 3. Run the FastAPI Backend

From `MarketMosaic/backend`:

```powershell
..\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Interactive API docs are available at `http://127.0.0.1:8000/docs`.

### 4. Run the Streamlit Frontend

From `MarketMosaic/`:

```powershell
.\.venv\Scripts\python.exe -m streamlit run frontend\app.py
```

---

## Running Tests

- **Frontend tests (`pytest`):**
  ```powershell
  .\.venv\Scripts\python.exe -m pytest frontend/tests/ -v
  ```
- **Backend tests (`unittest`):**
  ```powershell
  .\.venv\Scripts\python.exe -m unittest discover -s backend/tests -v
  ```

---

## Known Limitations

- **Analysis-Date Trend:** Because `GET /api/sentiment` does not currently include article `published_at`, the Sentiment Analysis page's trend chart groups mean polarity (`positive_score - negative_score`) by `analysed_at` calendar date.
- **News Content Scope:** GNews free-tier ingestion provides headlines and available snippets rather than guaranteed full article bodies; FinBERT inputs are truncated at `512` tokens.
- **Sentiment ≠ Misinformation:** FinBERT measures financial tone only; explainable misinformation-risk assessment (`risk_assessments`) is a separate downstream module.
