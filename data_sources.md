# MarketMosaic — Data Sources & Provider Research

**Project:** MarketMosaic (Indian Financial Intelligence and Misinformation-Risk Analysis Platform)
**Scope:** Four-day academic placement project
**Audience:** Project developers and placement evaluators only (not a public or commercial service)
**Budget:** ₹0 (free services and academic/research access routes only)
**Initial Coverage:** Eight NSE-listed Indian companies already seeded in SQLite (`HDFCBANK`, `ICICIBANK`, `TCS`, `INFY`, `RELIANCE`, `TATAMOTORS`, `ITC`, `SUNPHARMA`)

> **Status Note:** All external providers documented below are **proposed choices or research candidates**—none are currently integrated into the MarketMosaic backend. Specific plan quotas, licensing clauses, and redistribution permissions that have not yet been directly reviewed are explicitly marked **Pending verification**.

---

## 1. Project Data Requirements

To support MarketMosaic's analytics and misinformation-risk pipeline without fabricating any data, the platform requires:

- **Historical Daily OHLCV Market Data:** Open, High, Low, Close, and Volume time series for the eight seeded NSE companies (stored with explicit source, timestamp, and `historical` data-type classification).
- **Financial News Headlines and Available Snippets:** Article headlines and whatever summary/description text a provider supplies within its free-tier limits.
- **Article Provenance Metadata:** Publisher name, publication timestamp (`published_at`), and original source URL (`article_url`) for attribution and URL-based deduplication.
- **Official Company Disclosures (Where Accessible):** Public exchange filings or corporate announcements from official channels (such as NSE/BSE), when accessible without scraping restrictions or paid feeds.

---

## 2. News Provider: GNews *(Proposed Primary Candidate)*

- **Selection Status:** **Proposed** preferred prototype candidate for financial news ingestion (not yet integrated).
- **Official References:**
  - API Documentation: <https://docs.gnews.io/>
  - Pricing & Plans: <https://gnews.io/pricing>
- **Free-Plan Limits & Content Restrictions:**
  - GNews offers a free tier suitable for prototyping, subject to daily request/article limits and commercial/usage restrictions defined on its pricing page (**exact current request quotas and article-per-response caps: Pending verification** against <https://gnews.io/pricing>).
  - **No Full-Article Claim:** GNews free-plan responses provide headlines, metadata, and limited snippets/truncated content rather than guaranteed full article bodies. MarketMosaic must **not** assume or claim full-text article access from GNews.
- **Suitability:** Fits a ₹0 academic prototype because it provides structured JSON responses with headline, description/snippet, publisher, publication timestamp, and original article URL—all of which map cleanly to our `news_articles` table.

---

## 3. Market Data

### 3.1 `yfinance` *(Proposed Unofficial Development Fallback)*

- **Selection Status:** **Proposed** development fallback for historical daily OHLCV data (not yet integrated).
- **Nature & Limitations:**
  - `yfinance` is an **unofficial** open-source Python library that fetches data from Yahoo Finance endpoints; it is **not** an official Yahoo Finance API.
  - Data is **not guaranteed to be real-time**, complete, or continuously available, and upstream endpoint changes can break retrieval without notice.
  - **Terms Verification Required:** Applicable Yahoo Finance usage, attribution, and display terms must be verified before showing `yfinance`-sourced data in the evaluator-facing placement demo (**Status: Pending verification**).

### 3.2 NSE Data for Research *(Official Academic Route Under Investigation)*

- **Selection Status:** **Under investigation** as an official academic data route.
- **Official Reference:** <https://www.nse.in/static/research/initiatives-data-for-research>
- **Current Status:**
  - Identified as NSE's formal initiative for academic and research datasets.
  - **No Access Granted:** MarketMosaic has **not** applied for, received approval for, or obtained datasets from NSE Data for Research (**Status: Pending verification & application feasibility within the 4-day timeline**).

---

## 4. Other Providers Considered

| Provider | Status | Reason for Decision |
| :--- | :--- | :--- |
| **Upstox** | **Not Selected** (for evaluator-facing display) | Excluded from evaluator-facing demo display due to data redistribution restrictions in broker API terms (**specific clause details: Pending verification**). |
| **NewsAPI** | **Backup Only** | Free developer plan is restricted to development and testing use cases, making it unsuitable as the primary source for an evaluator-facing demo (**exact plan terms: Pending verification**). |

---

## 5. Data Integrity Rules

All data ingestion and analysis modules must enforce the following rules (aligned with `.agent/rules/marketmosaic.md`):

1. **Never Fabricate Data:** Never generate synthetic or placeholder stock prices, news articles, sentiment scores, or risk assessments as real market data.
2. **Mandatory Provenance Metadata:** Record `data_source`, retrieval/collection timestamp (`collected_at`), market/publication timestamp (`recorded_at` / `published_at`), and `data_type` on every ingested record.
3. **Distinguish Data Timeliness:** Explicitly classify market records as `historical`, `delayed`, or `live` (enforced via `CHECK(data_type IN ('live', 'delayed', 'historical'))` in `stock_data`).
4. **Deduplicate by URL:** Enforce uniqueness on `news_articles.article_url` so repeated ingestion runs never create duplicate article records.
5. **No Unfounded Misinformation Claims:** Never label an article as misinformation solely because FinBERT sentiment diverges from stock price movement. Risk indicators must be explainable and evidence-backed.
6. **Disclose Missing Data Clearly:** When a provider returns no data, rate-limits a request, or omits fields (such as full article text or trading volume), surface the gap explicitly in the API/UI rather than filling defaults.

---

## 6. Proposed Ingestion Architecture

When integration begins, ingestion will follow a modular four-stage pipeline:

1. **Provider Adapters:** Isolated client modules per external source (e.g., a GNews adapter, a market-data adapter) responsible only for HTTP/library calls, rate-limit handling, and raw response capture.
2. **Normalization & Validation:** Pydantic schemas and validation helpers that map provider-specific payloads into MarketMosaic's canonical fields, validate timestamps and numeric ranges, and enforce `data_type` and source attribution.
3. **SQLite Persistence:** Parameterized `sqlite3` inserts into `backend/data/marketmosaic.db` using `INSERT OR IGNORE` / upsert logic on `article_url` and foreign-key references to `companies(id)`.
4. **Analytics & NLP Processing:** Downstream FinBERT sentiment scoring (`sentiment_results`) and explainable risk-factor evaluation (`risk_assessments`) triggered only on validated, persisted articles.

---

## 7. Outstanding Decisions

The following items must be resolved before moving from database foundation to live ingestion:

1. **Final Market-Data Source & Permissions:** Confirm whether `yfinance` historical data is permissible for an internal academic placement demo, and determine whether NSE Data for Research is feasible within the four-day project window.
2. **News API Key & Account Setup:** Register a free GNews account, verify exact free-tier quotas and display rules, and configure `GNEWS_API_KEY` in `.env` (never committed to Git).
3. **Market-Data Schema Migration:** Review whether `stock_data` (currently `id, company_id, price, volume, recorded_at, data_source, data_type`) should be extended with `open_price`, `high_price`, `low_price`, and `close_price` columns to store full daily OHLCV bars cleanly.
4. **Provider Refresh Strategy:** Decide between on-demand manual refresh endpoints (safer for strict free-tier rate limits) versus scheduled background polling, and define caching/cooldown rules per company.
