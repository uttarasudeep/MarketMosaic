"""Integration tests for FastAPI misinformation-risk endpoints."""

from __future__ import annotations

import importlib
from pathlib import Path
import sqlite3
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.database import get_connection, init_db  # noqa: E402
from app.routes.risk import get_database_path, router as risk_router  # noqa: E402
from app.services.misinformation_risk import (  # noqa: E402
    INDICATOR_WEIGHTS,
    METHODOLOGY_NOTE,
    RiskAssessmentResult,
    RiskFactorResult,
)

# Check whether FinBERT route is importable (it is already registered in main.py)
# Tests never run FinBERT inference; they insert synthetic sentiment_results rows directly.


class RiskApiTests(unittest.TestCase):
    """Endpoint tests for /api/risk/analyse/{id}, /api/risk/article/{id}, and /api/risk."""

    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "risk_api_test.db"
        init_db(self.db_path)

        self.test_app = FastAPI()
        self.test_app.include_router(risk_router)
        self.test_app.dependency_overrides[get_database_path] = lambda: self.db_path
        self.client = TestClient(self.test_app)

    def tearDown(self) -> None:
        self.test_app.dependency_overrides.clear()
        self.temp_dir.cleanup()

    def _insert_article(
        self,
        *,
        company_id: int | None = 1,
        headline: str = "HDFC Bank posts steady quarterly deposit growth",
        content: str | None = "Retail deposit growth remained consistent in Q3.",
        publisher: str | None = "Mint",
        article_url: str = "https://example.com/hdfc-1",
        published_at: str | None = "2026-12-16T06:00:00Z",
    ) -> int:
        conn = get_connection(self.db_path)
        try:
            cur = conn.execute(
                """
                INSERT INTO news_articles (
                    company_id, headline, content, publisher, article_url, published_at, collected_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    company_id,
                    headline,
                    content,
                    publisher,
                    article_url,
                    published_at,
                    "2026-12-16T12:00:00Z",
                ),
            )
            conn.commit()
            return int(cur.lastrowid)
        finally:
            conn.close()

    def _insert_sentiment(
        self,
        *,
        article_id: int,
        positive: float = 0.65,
        negative: float = 0.10,
        neutral: float = 0.25,
        predicted: str = "positive",
    ) -> None:
        conn = get_connection(self.db_path)
        try:
            conn.execute(
                """
                INSERT INTO sentiment_results (
                    article_id, model_name, positive_score, negative_score,
                    neutral_score, predicted_sentiment
                ) VALUES (?, ?, ?, ?, ?, ?);
                """,
                (article_id, "ProsusAI/finbert", positive, negative, neutral, predicted),
            )
            conn.commit()
        finally:
            conn.close()

    def _insert_stock_bar(
        self,
        *,
        company_id: int = 1,
        recorded_at: str,
        close_price: float,
    ) -> None:
        conn = get_connection(self.db_path)
        try:
            conn.execute(
                """
                INSERT INTO stock_data (
                    company_id, price, open_price, high_price, low_price, close_price,
                    volume, recorded_at, collected_at, data_source, data_type
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    company_id,
                    close_price,
                    close_price,
                    close_price,
                    close_price,
                    close_price,
                    100000,
                    recorded_at,
                    "2026-12-17T00:00:00Z",
                    "yfinance",
                    "historical",
                ),
            )
            conn.commit()
        finally:
            conn.close()

    # 1. Successful risk assessment & persistence
    def test_post_analyse_article_risk_success_and_persists(self) -> None:
        article_id = self._insert_article(company_id=1)
        self._insert_sentiment(article_id=article_id, positive=0.65, negative=0.10, neutral=0.25)
        self._insert_stock_bar(company_id=1, recorded_at="2026-12-15", close_price=1600.0)
        self._insert_stock_bar(company_id=1, recorded_at="2026-12-16", close_price=1625.0)

        resp = self.client.post(f"/api/risk/analyse/{article_id}")

        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body["article_id"], article_id)
        self.assertGreater(body["id"], 0)
        self.assertEqual(body["risk_level"], "Low")
        self.assertIsNotNone(body["risk_score"])
        self.assertTrue(body["is_sufficient_coverage"])
        self.assertGreaterEqual(body["coverage_ratio"], 0.40)
        self.assertEqual(body["min_coverage_threshold"], 0.40)
        self.assertIn("extreme_sentiment", body["evaluated_indicator_names"])
        self.assertIn("sentiment_price_divergence", body["evaluated_indicator_names"])
        self.assertEqual(len(body["risk_factors"]), 5)
        self.assertIn("heuristic design choices", body["methodology_note"])

    # 2. Assessment with Insufficient Data (< 40% coverage)
    def test_post_analyse_returns_insufficient_data_when_coverage_below_threshold(self) -> None:
        article_id = self._insert_article(company_id=3, article_url="https://example.com/tcs-only")

        resp = self.client.post(f"/api/risk/analyse/{article_id}")

        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body["risk_level"], "Insufficient Data")
        self.assertEqual(body["risk_score"], 0.0)
        self.assertAlmostEqual(body["coverage_ratio"], 0.20, places=4)
        self.assertFalse(body["is_sufficient_coverage"])
        self.assertEqual(body["indicators_evaluated"], 1)

    # 3. Assessment with NULL risk_score preserved (not converted to 0)
    def test_post_analyse_preserves_null_risk_score(self) -> None:
        article_id = self._insert_article(company_id=2, article_url="https://example.com/icici-null")
        unavailable = tuple(
            RiskFactorResult(
                name=name,
                label=name,
                status="unavailable",
                score=None,
                weight=weight,
                effective_weight=0.0,
                weighted_contribution=None,
                evidence={},
                reason="Unavailable",
                unavailable_reason="Missing data",
            )
            for name, weight in INDICATOR_WEIGHTS.items()
        )
        null_result = RiskAssessmentResult(
            article_id=article_id,
            risk_score=None,
            risk_level="Insufficient Data",
            coverage_ratio=0.0,
            min_coverage_threshold=0.40,
            is_sufficient_coverage=False,
            indicators_evaluated=0,
            indicators_unavailable=4,
            evaluated_indicator_names=(),
            risk_factors=unavailable,
            explanation="No indicators could be evaluated.",
            methodology_note=METHODOLOGY_NOTE,
            assessed_at="2026-12-19 10:00:00",
        )

        with patch("app.routes.risk.assess_article_risk", return_value=null_result):
            resp = self.client.post(f"/api/risk/analyse/{article_id}")

        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertIsNone(body["risk_score"])
        self.assertEqual(body["risk_level"], "Insufficient Data")

        listed = self.client.get("/api/risk").json()
        self.assertEqual(listed["total"], 1)
        self.assertIsNone(listed["items"][0]["risk_score"])

    # 4. Nonexistent and invalid article IDs
    def test_nonexistent_and_invalid_article_ids(self) -> None:
        self.assertEqual(self.client.post("/api/risk/analyse/99999").status_code, 404)
        self.assertEqual(self.client.get("/api/risk/article/99999").status_code, 404)
        self.assertEqual(self.client.post("/api/risk/analyse/0").status_code, 422)
        self.assertEqual(self.client.get("/api/risk/article/0").status_code, 422)

    # 5 & 6. Assessment history (multiple records newest-first + empty history)
    def test_article_history_empty_and_multiple_records_newest_first(self) -> None:
        article_id = self._insert_article(company_id=4, article_url="https://example.com/infy-hist")

        empty_hist = self.client.get(f"/api/risk/article/{article_id}")
        self.assertEqual(empty_hist.status_code, 200)
        self.assertEqual(
            empty_hist.json(),
            {"article_id": article_id, "total": 0, "items": []},
        )

        # First assessment: Insufficient Data (only metadata)
        r1 = self.client.post(f"/api/risk/analyse/{article_id}").json()
        # Add extreme sentiment -> second assessment appends new row
        self._insert_sentiment(article_id=article_id, positive=0.98, negative=0.01, neutral=0.01)
        r2 = self.client.post(f"/api/risk/analyse/{article_id}").json()

        hist = self.client.get(f"/api/risk/article/{article_id}")
        self.assertEqual(hist.status_code, 200)
        data = hist.json()
        self.assertEqual(data["article_id"], article_id)
        self.assertEqual(data["total"], 2)
        self.assertEqual([item["id"] for item in data["items"]], [r2["id"], r1["id"]])
        self.assertEqual(data["items"][0]["risk_level"], "High")
        self.assertEqual(data["items"][1]["risk_level"], "Insufficient Data")

    # 7-12. Listing, symbol filter, risk_level filter, score range, search, pagination
    def test_list_risk_filters_search_and_pagination(self) -> None:
        empty = self.client.get("/api/risk")
        self.assertEqual(empty.status_code, 200)
        self.assertEqual(empty.json(), {"total": 0, "limit": 20, "offset": 0, "items": []})

        art1 = self._insert_article(
            company_id=1,
            headline="HDFC Bank steady retail lending update",
            article_url="https://example.com/list-hdfc",
        )
        self._insert_sentiment(article_id=art1, positive=0.60, negative=0.10, neutral=0.30)
        self._insert_stock_bar(company_id=1, recorded_at="2026-12-15", close_price=100.0)
        self._insert_stock_bar(company_id=1, recorded_at="2026-12-16", close_price=102.0)

        art2 = self._insert_article(
            company_id=3,
            headline="TCS unexpected contract shock claim",
            article_url="https://example.com/list-tcs",
        )
        self._insert_sentiment(
            article_id=art2, positive=0.98, negative=0.01, neutral=0.01, predicted="positive"
        )
        self._insert_stock_bar(company_id=3, recorded_at="2026-12-15", close_price=4000.0)
        self._insert_stock_bar(company_id=3, recorded_at="2026-12-16", close_price=3800.0)

        art3 = self._insert_article(
            company_id=5,
            headline="Reliance Industries energy update",
            article_url="https://example.com/list-ril",
        )

        self.assertEqual(self.client.post(f"/api/risk/analyse/{art1}").status_code, 200)
        self.assertEqual(self.client.post(f"/api/risk/analyse/{art2}").status_code, 200)
        self.assertEqual(self.client.post(f"/api/risk/analyse/{art3}").status_code, 200)

        # Unfiltered
        all_resp = self.client.get("/api/risk").json()
        self.assertEqual(all_resp["total"], 3)
        self.assertEqual(len(all_resp["items"]), 3)

        # Filter by company symbol
        tcs_resp = self.client.get("/api/risk", params={"symbol": "tcs"}).json()
        self.assertEqual(tcs_resp["total"], 1)
        self.assertEqual(tcs_resp["items"][0]["company_symbol"], "TCS")
        self.assertEqual(tcs_resp["items"][0]["risk_level"], "High")

        # Filter by risk_level
        low_resp = self.client.get("/api/risk", params={"risk_level": "low"}).json()
        self.assertEqual(low_resp["total"], 1)
        self.assertEqual(low_resp["items"][0]["company_symbol"], "HDFCBANK")

        insuff_resp = self.client.get(
            "/api/risk", params={"risk_level": "Insufficient Data"}
        ).json()
        self.assertEqual(insuff_resp["total"], 1)
        self.assertEqual(insuff_resp["items"][0]["company_symbol"], "RELIANCE")

        # Score range filter
        high_scores = self.client.get(
            "/api/risk", params={"min_score": 50.0, "max_score": 100.0}
        ).json()
        self.assertEqual(high_scores["total"], 1)
        self.assertEqual(high_scores["items"][0]["company_symbol"], "TCS")

        # Text search
        search_resp = self.client.get("/api/risk", params={"q": "retail lending"}).json()
        self.assertEqual(search_resp["total"], 1)
        self.assertEqual(search_resp["items"][0]["article_id"], art1)

        # Pagination
        p1 = self.client.get("/api/risk", params={"limit": 2, "offset": 0}).json()
        p2 = self.client.get("/api/risk", params={"limit": 2, "offset": 2}).json()
        self.assertEqual(p1["total"], 3)
        self.assertEqual(len(p1["items"]), 2)
        self.assertEqual(len(p2["items"]), 1)
        self.assertNotEqual(p1["items"][0]["id"], p2["items"][0]["id"])

    # 13 & 14. Invalid risk_level and invalid score range
    def test_invalid_query_filters_return_400_or_422(self) -> None:
        self.assertEqual(
            self.client.get("/api/risk", params={"risk_level": "FakeLevel"}).status_code,
            400,
        )
        self.assertEqual(
            self.client.get("/api/risk", params={"min_score": 80.0, "max_score": 20.0}).status_code,
            400,
        )
        self.assertEqual(
            self.client.get("/api/risk", params={"q": "   "}).status_code,
            400,
        )
        self.assertEqual(
            self.client.get("/api/risk", params={"limit": 0}).status_code,
            422,
        )

    # 15. Database error handling returns safe 500 without stack trace
    def test_database_error_returns_safe_500(self) -> None:
        article_id = self._insert_article(company_id=6, article_url="https://example.com/db-err")

        with patch(
            "app.routes.risk.persist_risk_assessment",
            side_effect=sqlite3.OperationalError("secret internal sql detail"),
        ):
            resp = self.client.post(f"/api/risk/analyse/{article_id}")

        self.assertEqual(resp.status_code, 500)
        self.assertNotIn("secret internal sql detail", resp.text)
        self.assertIn("database error", resp.json()["detail"].lower())

        with patch(
            "app.routes.risk.query_risk_assessments",
            side_effect=sqlite3.OperationalError("secret internal query error"),
        ):
            list_resp = self.client.get("/api/risk")

        self.assertEqual(list_resp.status_code, 500)
        self.assertNotIn("secret internal query error", list_resp.text)

    # 16. Verify main.py registers /api/risk alongside all existing routers
    def test_main_app_registers_risk_and_existing_routers(self) -> None:
        fake_torch = SimpleNamespace(Tensor=object)
        fake_transformers = SimpleNamespace(
            AutoModelForSequenceClassification=object,
            AutoTokenizer=object,
        )
        with patch.dict(
            sys.modules,
            {"torch": fake_torch, "transformers": fake_transformers},
        ):
            main_module = importlib.import_module("app.main")
            route_paths = set(main_module.app.openapi()["paths"].keys())

        for expected_path in (
            "/health",
            "/api/companies",
            "/api/market-data/import",
            "/api/news",
            "/api/news/ingest",
            "/api/sentiment",
            "/api/sentiment/analyse/{article_id}",
            "/api/risk",
            "/api/risk/analyse/{article_id}",
            "/api/risk/article/{article_id}",
        ):
            self.assertIn(expected_path, route_paths)
