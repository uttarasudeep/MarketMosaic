# MarketMosaic Backend — News Pipeline & Explainable Risk Engine

FastAPI + raw `sqlite3` backend for **MarketMosaic — Indian Financial Intelligence & Misinformation Risk Analysis Platform**.

---

## 1. Financial News Ingestion Architecture

```text
GNews API v4 (/search, X-Api-Key header)
  └─ app/services/gnews_provider.py      # Isolated HTTP client, parameter validation & JSON parsing
       └─ app/services/news_ingestion.py # Sequential company queries, 1 req/sec pacing & error isolation
            ├─ app/services/news_preprocessing.py  # Pure HTML/whitespace cleaning, URL & UTC ISO-8601 validation
            └─ app/services/news_persistence.py    # URL deduplication & raw sqlite3 transactions (`news_articles`)
                 └─ app/routes/news.py             # FastAPI endpoints (`POST /api/news/ingest`, `GET /api/news`)
```

### Supported Companies & Deduplication Strategy

1. All 8 seeded NSE-listed issuers (`HDFCBANK`, `ICICIBANK`, `TCS`, `INFY`, `RELIANCE`, `TATAMOTORS`, `ITC`, `SUNPHARMA`) are resolved dynamically from SQLite (`companies`) and queried with curated company-specific queries (`COMPANY_SEARCH_QUERIES`). Additional companies fall back to `"<Company Name>" OR <SYMBOL>`.
2. Companies are processed sequentially in deterministic `companies.id ASC` order; the first match for an `article_url` sets `company_id`.
3. Duplicate `article_url` values within a batch or already in `news_articles` are skipped without overwriting existing non-empty metadata (`headline`, `content`, `publisher`, `published_at`, `company_id`).
4. `published_at` is normalized to UTC (`YYYY-MM-DDTHH:MM:SSZ`) when provided (or kept `NULL` if missing—never replaced with the current time), while `collected_at` records ingestion time separately.

### Environment & GNews Free-Tier Disclosures

1. Copy `.env.example` at the repository root to `.env` (ignored by `.gitignore`) and set `GNEWS_API_KEY`. Never commit `.env`, hardcode keys, or place API keys in URLs or logs (`GNewsProviderClient` uses the `X-Api-Key` header).
2. Standard GNews free-tier limits: **100 requests/day**, **1 request/second** (paced at `1.05s`), maximum **10 articles/request**, **12-hour delay** (not real-time), and **250-character truncated content snippets**. MarketMosaic never scrapes external pages or fabricates missing text.

---

## 2. Explainable Misinformation-Risk Engine

```text
news_articles + sentiment_results + stock_data
  └─ app/services/misinformation_risk.py  # Deterministic indicator evaluation & coverage-aware aggregation
       └─ app/services/risk_persistence.py # Raw sqlite3 append-only persistence (`risk_assessments`)
            └─ app/routes/risk.py          # POST /api/risk/analyse/{article_id}, GET /api/risk/article/{id}, GET /api/risk
```

### Core Safeguard: Risk Scoring vs. Proof of Misinformation

MarketMosaic is **not** a definitive fake-news classifier. All indicator weights, piecewise mappings, and risk-level thresholds are **heuristic design choices** used to surface unusual signals for human verification—never scientifically calibrated probabilities of falsehood. An article is never declared false merely because its sentiment is strong, differs from stock movement, or has incomplete metadata.

### Indicators, Weights, Formulas & Unavailable Conditions

| Indicator | Weight | Suspicious Threshold | Unavailable Conditions |
|---|---:|---:|---|
| **1. Extreme Sentiment Polarity** (`extreme_sentiment`) | `0.25` | `score >= 60.0` | No `sentiment_results` row for `article_id`, or `positive_score` / `negative_score` / `neutral_score` is `NULL`/non-finite. |
| **2. Sentiment-Price Divergence** (`sentiment_price_divergence`) | `0.35` | `score >= 50.0` | `company_id` is `NULL`; `published_at` is missing/invalid; no `sentiment_results` row; no valid `stock_data` (`close_price > 0`); multiple `data_source`s in the selected `data_type` without explicit `data_source`; missing `C_pre` within 7d or `C_post` within 5d. |
| **3. Source Metadata Completeness** (`source_metadata_completeness`) | `0.20` | `score >= 50.0` | Always evaluable for a persisted `news_articles` row. |
| **4. Duplicate / Repeated Content** (`duplicate_or_repeated_content`) | `0.20` | `score >= 50.0` | Zero other comparison articles (`id != article_id`) exist in `news_articles` within scope. |
| **5. Publisher Credibility** (`publisher_credibility`) | `0.00` (Excluded) | Excluded | Always `unavailable` (`excluded: true`) because no curated, verifiable Indian publisher credibility registry exists in the repository; reputation scores are never fabricated. |

#### Detailed Indicator Calculations

1. **Extreme Sentiment Polarity (`weight = 0.25`)** — reads the latest `sentiment_results` row without re-running FinBERT:
   - `polarity_strength = |positive_score - negative_score|` in `[0, 1]`
   - `non_neutrality = clamp(1 - neutral_score, 0, 1)`
   - `raw_extremity = clamp(polarity_strength * non_neutrality, 0, 1)`
   - Piecewise continuous mapping to `[0, 100]` around pivot `0.65`:
     - `raw_extremity <= 0.65`: `round((raw_extremity / 0.65) * 25.0, 2)`
     - `raw_extremity > 0.65`: `round(25.0 + ((raw_extremity - 0.65) / 0.35) * 75.0, 2)`
   - *Limitation:* Genuine earnings surprises, regulatory rulings, and macro shocks also produce concentrated FinBERT polarity.

2. **Sentiment–Price Divergence (`weight = 0.35`)** — reuses `financial_analytics.normalize_timestamp_ist`, `deduplicate_observations_by_date`, `_resolve_data_source`, and `_fetch_observations` (single-source isolation across `historical`, then `delayed`, then `live` unless `data_type`/`data_source` are specified):
   - Converts `published_at` to `Asia/Kolkata` (IST) and compares against NSE market close `15:30:00 IST`:
     - **Trading date at/before 15:30 IST:** `C_pre` = latest prior trading close within 7 calendar days; `C_post` = same-day close.
     - **Trading date after 15:30 IST:** `C_pre` = same-day close; `C_post` = earliest subsequent trading close within 5 calendar days.
     - **Non-trading date (weekend or NSE holiday):** `C_pre` = latest prior trading close within 7 calendar days; `C_post` = earliest subsequent trading close within 5 calendar days.
   - `return_pct = ((C_post - C_pre) / C_pre) * 100`, `polarity = positive_score - negative_score`.
   - If `predicted_sentiment == "neutral"`, `|polarity| < 0.25`, or `polarity * return_pct >= 0`, `score = 0.0` (`normal`).
   - When `polarity * return_pct < 0` (opposite directions):
     - `|return_pct| <= 0.50%`: `round(|polarity| * 15.0, 2)`
     - `|return_pct| > 0.50%`: `round(|polarity| * (15.0 + min(1.0, (|return_pct| - 0.50) / 3.50) * 85.0), 2)`
   - *Limitation:* Markets often move on macro factors or "buy the rumour, sell the news"; divergence is an investigative prompt, not proof of misinformation.

3. **Source Metadata Completeness (`weight = 0.20`)** — audits nullable/validatable `news_articles` columns:
   - Missing/blank `publisher`: `+35.0`
   - Missing/blank/unparseable `published_at`: `+25.0`
   - Missing/invalid `article_url` (validated via `validate_article_url`): `+25.0`
   - Missing/blank `content` snippet: `+15.0`
   - `score = min(100.0, sum_of_penalties)`. Incomplete metadata reflects upstream feed gaps rather than factual falsity.

4. **Duplicate / Repeated Content (`weight = 0.20`)** — compares against other `news_articles` rows (`id != article_id`, scoped to the same `company_id` when present):
   - `exact_dup_count`: count of other rows with matching normalized alphanumeric headline and distinct `article_url`.
   - `max_jaccard`: maximum alphanumeric token Jaccard similarity on `headline + content` (evaluated when both articles have `>= 5` tokens).
   - If `exact_dup_count == 0` and `max_jaccard < 0.60`, `score = 0.0`; else `round(min(100.0, exact_dup_count * 40.0 + (max(0.0, max_jaccard - 0.60) / 0.40) * 60.0), 2)`.
   - *Limitation:* Legitimate wire syndication across outlets can also create high textual overlap.

### Coverage-Aware Aggregation & Classification

- Only scorable indicators with status `normal` or `suspicious` (`E`) enter the score calculation. Unavailable indicators are **never** treated as `0`-risk evidence.
- `coverage_ratio = round(sum(w_i for i in E) / 1.0, 4)`
- For each `i in E`: `effective_weight_i = w_i / sum(w_j for j in E)` and `weighted_contribution_i = round(effective_weight_i * score_i, 2)`.
- `risk_score = round(sum(effective_weight_i * score_i for i in E), 2)` when `|E| > 0`, else `None` (`NULL` in SQLite).
- **Minimum coverage rule (`DEFAULT_MIN_COVERAGE_THRESHOLD = 0.40`, 40%):**
  - If `risk_score is None` or `coverage_ratio < 0.40` → `risk_level = "Insufficient Data"` (preserving the provisional `risk_score` and `coverage_ratio` rather than mislabeling sparse evidence as `Low` risk).
  - Otherwise (`coverage_ratio >= 0.40`):
    - `0.00 – 24.99` → `Low`
    - `25.00 – 49.99` → `Moderate`
    - `50.00 – 74.99` → `High`
    - `75.00 – 100.00` → `Critical`

---

## 3. SQLite Persistence (`risk_assessments`)

Implemented in `app/services/risk_persistence.py` using raw `sqlite3` and parameterized SQL (no schema migration required):

- **Table columns:** `id`, `article_id`, `risk_score` (`REAL`, nullable), `risk_level` (`TEXT`), `risk_factors` (`TEXT`), `explanation` (`TEXT`), `assessed_at` (`TIMESTAMP`).
- **JSON evidence envelope:** `risk_factors` stores a JSON object containing `coverage_ratio`, `min_coverage_threshold`, `is_sufficient_coverage`, `indicators_evaluated`, `indicators_unavailable`, `evaluated_indicator_names`, `methodology_note`, and `factors` (each factor's `name`, `label`, `status`, `score`, `weight`, `effective_weight`, `weighted_contribution`, `evidence`, `reason`, and `unavailable_reason`).
- **Append-only history:** `persist_risk_assessment()` inserts a new row on every run so historical re-assessments remain auditable. `NULL` `risk_score` values are stored and returned as SQL `NULL` / JSON `null`.
- **History & filtering:** `get_risk_history()` returns assessments for an article ordered newest-first (`assessed_at DESC, id DESC`). `query_risk_assessments()` joins `news_articles` and `companies`, supporting `symbol`, `risk_level`, `min_score`, `max_score` (numeric range filters exclude `NULL` scores), escaped `LIKE` text search `q`, and `limit`/`offset` pagination.

---

## 4. Backend API Endpoints

### `POST /api/risk/analyse/{article_id}`

Computes and persists a new risk assessment for an existing `news_articles` row without re-running FinBERT.

- **Path parameter:** `article_id` (`int >= 1`)
- **Optional query parameters:** `data_type` (`historical` | `delayed` | `live`), `data_source` (`str`)
- **Responses:** `200 OK` (`RiskAssessmentResponse`), `400 Bad Request` (invalid params), `404 Not Found` (missing article), `422 Unprocessable Entity`, `500 Internal Server Error`

Example `200 OK` response (with an unavailable indicator and `null` factor score):

```json
{
  "id": 1,
  "article_id": 12,
  "risk_score": 11.11,
  "risk_level": "Low",
  "coverage_ratio": 0.45,
  "min_coverage_threshold": 0.4,
  "is_sufficient_coverage": true,
  "indicators_evaluated": 2,
  "indicators_unavailable": 3,
  "evaluated_indicator_names": [
    "extreme_sentiment",
    "source_metadata_completeness"
  ],
  "risk_factors": [
    {
      "name": "extreme_sentiment",
      "label": "Extreme Sentiment Polarity",
      "status": "normal",
      "score": 20.0,
      "weight": 0.25,
      "effective_weight": 0.5556,
      "weighted_contribution": 11.11,
      "evidence": {
        "positive_score": 0.65,
        "negative_score": 0.1,
        "neutral_score": 0.25,
        "predicted_sentiment": "positive",
        "polarity_strength": 0.55,
        "non_neutrality": 0.75,
        "raw_extremity": 0.4125,
        "pivot": 0.65
      },
      "reason": "Heuristic signal within normal bounds (raw_extremity=0.412, score=20.00, predicted='positive').",
      "unavailable_reason": null
    },
    {
      "name": "sentiment_price_divergence",
      "label": "Sentiment-Price Divergence",
      "status": "unavailable",
      "score": null,
      "weight": 0.35,
      "effective_weight": 0.0,
      "weighted_contribution": null,
      "evidence": {
        "company_id": 1,
        "published_at_ist": "2026-12-16T11:30:00+05:30",
        "checked_data_types": ["historical", "delayed", "live"]
      },
      "reason": "Indicator unavailable because no historical or market stock_data records exist for this company.",
      "unavailable_reason": "No stock_data found for company_id=1."
    }
  ],
  "explanation": "Evaluated 2 of 4 scorable indicators (45.0% weight coverage >= 40% threshold). Weighted score is 11.11/100 (Low). Included: extreme_sentiment, source_metadata_completeness. No individual indicators exceeded suspicious heuristic thresholds. Unavailable: sentiment_price_divergence, duplicate_or_repeated_content, publisher_credibility.",
  "methodology_note": "Weights, thresholds, and indicator mappings are heuristic design choices for analytical anomaly detection—not scientifically calibrated probabilities of misinformation. High scores warrant human verification rather than automated accusations.",
  "assessed_at": "2026-12-19 08:40:00"
}
```

### `GET /api/risk/article/{article_id}`

Returns chronological assessment history (newest first) for `article_id`.

- **Path parameter:** `article_id` (`int >= 1`)
- **Responses:** `200 OK` (`RiskHistoryResponse`: `{"article_id": 12, "total": 1, "items": [...]}` — `items: []` if unassessed), `404 Not Found`, `422 Unprocessable Entity`, `500 Internal Server Error`

### `GET /api/risk`

Lists paginated risk assessments joined with `news_articles` and `companies`.

- **Query parameters:** `symbol`, `risk_level` (`Low`, `Moderate`, `High`, `Critical`, `Insufficient Data`), `min_score` (`0..100`), `max_score` (`0..100`), `q` (search headline/explanation/company), `limit` (`1..100`, default `20`), `offset` (`>= 0`, default `0`).
- **Responses:** `200 OK` (`RiskListResponse`: `{"total": ..., "limit": 20, "offset": 0, "items": [...]}` preserving `risk_score: null` when applicable), `400 Bad Request` (invalid `risk_level`, `min_score > max_score`, or blank strings), `422 Unprocessable Entity`, `500 Internal Server Error`.

### News Endpoints

- `POST /api/news/ingest`: Optional JSON `{"symbol": "HDFCBANK", "max_articles_per_company": 10, "lang": "en", "country": "in"}`.
- `GET /api/news`: Query params `symbol`, `q`, `publisher`, `limit` (`1..100`), `offset` (`>= 0`).

---

## 5. Running the Backend & Tests

From `MarketMosaic/backend`:

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Swagger UI: `http://127.0.0.1:8000/docs`

> **Environment Note (`torch` / `transformers`):** `app/main.py` imports `app.routes.sentiment`, which imports `torch` and `transformers` via `app/services/sentiment_analysis.py`. Neither `torch` nor `transformers` is listed in `backend/requirements.txt` or installed in the local `backend/.venv`. To start `uvicorn app.main:app` or run `test_sentiment_analysis.py` / `test_sentiment_api.py` / `app.main`-importing API suites, install CPU PyTorch and `transformers` into the backend environment first.

Run the risk engine, persistence, API, news, analytics, CSV, and database tests:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_misinformation_risk.py tests/test_risk_persistence.py tests/test_risk_api.py tests/test_gnews_provider.py tests/test_news_preprocessing.py tests/test_news_persistence.py tests/test_news_ingestion.py tests/test_financial_analytics.py tests/test_stock_csv_ingestion.py tests/test_database_and_companies.py -k "not CompaniesApiTests" -v
```
