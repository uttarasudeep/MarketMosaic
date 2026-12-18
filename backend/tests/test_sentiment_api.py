"""Integration tests for /api/sentiment endpoints."""

from __future__ import annotations

from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.database import get_connection, init_db  # noqa: E402
from app.main import app  # noqa: E402
from app.routes.sentiment import get_database_path, get_sentiment_analyzer  # noqa: E402
from app.services.sentiment_analysis import SentimentResult  # noqa: E402


class FakeSentimentAnalyzer:
    """Deterministic fake analyzer that records inputs without loading FinBERT."""

    def __init__(
        self,
        *,
        results: list[SentimentResult] | None = None,
        error: Exception | None = None,
    ) -> None:
        self._results = list(results) if results is not None else [
            SentimentResult(
                positive_score=0.82,
                negative_score=0.06,
                neutral_score=0.12,
                predicted_sentiment="positive",
                model_name="ProsusAI/finbert",
            )
        ]
        self._error = error
        self.calls: list[tuple[str, str | None]] = []

    def analyze(self, headline: str, content: str | None = None) -> SentimentResult:
        self.calls.append((headline, content))
        if self._error is not None:
            raise self._error
        if len(self._results) > 1:
            return self._results.pop(0)
        return self._results[0]


class SentimentApiTests(unittest.TestCase):
    """Endpoint tests for /api/sentiment with isolated SQLite and mocked analyzer."""

    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "sentiment_api_test.db"
        init_db(self.db_path)

        # Guard against any accidental real Hugging Face model loading during tests.
        self._tok_patcher = patch(
            "app.services.sentiment_analysis.AutoTokenizer.from_pretrained",
            side_effect=AssertionError("Real tokenizer must not be loaded in API tests."),
        )
        self._model_patcher = patch(
            "app.services.sentiment_analysis.AutoModelForSequenceClassification.from_pretrained",
            side_effect=AssertionError("Real model must not be loaded in API tests."),
        )
        self._tok_patcher.start()
        self._model_patcher.start()

        app.dependency_overrides[get_database_path] = lambda: self.db_path
        self.fake_analyzer = FakeSentimentAnalyzer()
        app.dependency_overrides[get_sentiment_analyzer] = lambda: self.fake_analyzer
        self.client = TestClient(app)

    def tearDown(self) -> None:
        app.dependency_overrides.clear()
        self._tok_patcher.stop()
        self._model_patcher.stop()
        self.temp_dir.cleanup()

    def _insert_article(
        self,
        *,
        symbol: str | None = "TCS",
        headline: str = "TCS reports steady quarterly revenue growth",
        content: str | None = "Operating margins remained resilient in Q3.",
        article_url: str = "https://example.com/tcs-q3",
    ) -> int:
        conn = get_connection(self.db_path)
        try:
            company_id: int | None = None
            if symbol is not None:
                row = conn.execute(
                    "SELECT id FROM companies WHERE symbol = ?;", (symbol,)
                ).fetchone()
                self.assertIsNotNone(row)
                company_id = int(row["id"])

            cur = conn.execute(
                "INSERT INTO news_articles (company_id, headline, content, article_url) "
                "VALUES (?, ?, ?, ?);",
                (company_id, headline, content, article_url),
            )
            conn.commit()
            return int(cur.lastrowid)
        finally:
            conn.close()

    def test_analyse_article_success_passes_text_and_persists_fields(self) -> None:
        article_id = self._insert_article(
            symbol="HDFCBANK",
            headline="HDFC Bank posts steady deposit growth",
            content="Retail term deposits expanded in the December quarter.",
            article_url="https://example.com/hdfc-deposits",
        )

        resp = self.client.post(f"/api/sentiment/analyse/{article_id}")
        self.assertEqual(resp.status_code, 200)
        body = resp.json()

        self.assertGreater(body["id"], 0)
        self.assertEqual(body["article_id"], article_id)
        self.assertAlmostEqual(body["positive_score"], 0.82)
        self.assertAlmostEqual(body["negative_score"], 0.06)
        self.assertAlmostEqual(body["neutral_score"], 0.12)
        self.assertEqual(body["predicted_sentiment"], "positive")
        self.assertEqual(body["model_name"], "ProsusAI/finbert")
        self.assertTrue(body["analysed_at"])

        self.assertEqual(
            self.fake_analyzer.calls,
            [
                (
                    "HDFC Bank posts steady deposit growth",
                    "Retail term deposits expanded in the December quarter.",
                )
            ],
        )

    def test_second_analysis_creates_separate_history_record(self) -> None:
        article_id = self._insert_article(article_url="https://example.com/tcs-repeat")
        first_res = SentimentResult(
            positive_score=0.75,
            negative_score=0.10,
            neutral_score=0.15,
            predicted_sentiment="positive",
            model_name="ProsusAI/finbert",
        )
        second_res = SentimentResult(
            positive_score=0.10,
            negative_score=0.70,
            neutral_score=0.20,
            predicted_sentiment="negative",
            model_name="ProsusAI/finbert",
        )
        analyzer = FakeSentimentAnalyzer(results=[first_res, second_res])
        app.dependency_overrides[get_sentiment_analyzer] = lambda: analyzer

        r1 = self.client.post(f"/api/sentiment/analyse/{article_id}")
        r2 = self.client.post(f"/api/sentiment/analyse/{article_id}")

        self.assertEqual(r1.status_code, 200)
        self.assertEqual(r2.status_code, 200)
        self.assertNotEqual(r1.json()["id"], r2.json()["id"])
        self.assertEqual(r1.json()["predicted_sentiment"], "positive")
        self.assertEqual(r2.json()["predicted_sentiment"], "negative")

    def test_analyse_nonexistent_and_invalid_article_id(self) -> None:
        not_found = self.client.post("/api/sentiment/analyse/999999")
        self.assertEqual(not_found.status_code, 404)

        zero_id = self.client.post("/api/sentiment/analyse/0")
        self.assertEqual(zero_id.status_code, 422)

        neg_id = self.client.post("/api/sentiment/analyse/-5")
        self.assertEqual(neg_id.status_code, 422)

        str_id = self.client.post("/api/sentiment/analyse/abc")
        self.assertEqual(str_id.status_code, 422)

    def test_analyse_maps_value_error_to_400_and_runtime_error_to_503(self) -> None:
        article_id = self._insert_article(article_url="https://example.com/tcs-errors")

        app.dependency_overrides[get_sentiment_analyzer] = lambda: FakeSentimentAnalyzer(
            error=ValueError("Headline must be a non-empty string.")
        )
        bad_resp = self.client.post(f"/api/sentiment/analyse/{article_id}")
        self.assertEqual(bad_resp.status_code, 400)

        app.dependency_overrides[get_sentiment_analyzer] = lambda: FakeSentimentAnalyzer(
            error=RuntimeError("Model cache C:\\internal\\path failed")
        )
        unavail_resp = self.client.post(f"/api/sentiment/analyse/{article_id}")
        self.assertEqual(unavail_resp.status_code, 503)
        self.assertNotIn("C:\\internal", unavail_resp.json()["detail"])

    def test_analyse_sqlite_errors_map_to_500_without_leaking_paths(self) -> None:
        article_id = self._insert_article(article_url="https://example.com/tcs-db-err")

        with patch(
            "app.routes.sentiment._fetch_article_text",
            side_effect=sqlite3.OperationalError("unable to open C:\\secret\\db"),
        ):
            fetch_err = self.client.post(f"/api/sentiment/analyse/{article_id}")
        self.assertEqual(fetch_err.status_code, 500)
        self.assertNotIn("C:\\secret", fetch_err.json()["detail"])

        with patch(
            "app.routes.sentiment.persist_sentiment_result",
            side_effect=sqlite3.OperationalError("disk I/O error on C:\\secret\\db"),
        ):
            persist_err = self.client.post(f"/api/sentiment/analyse/{article_id}")
        self.assertEqual(persist_err.status_code, 500)
        self.assertNotIn("C:\\secret", persist_err.json()["detail"])

    def test_invalid_sentiment_result_rejected_by_persistence_creates_no_record(self) -> None:
        article_id = self._insert_article(article_url="https://example.com/tcs-invalid-res")
        malformed = SentimentResult(
            positive_score=1.5,
            negative_score=-0.2,
            neutral_score=0.0,
            predicted_sentiment="bullish",
            model_name="ProsusAI/finbert",
        )
        app.dependency_overrides[get_sentiment_analyzer] = lambda: FakeSentimentAnalyzer(
            results=[malformed]
        )

        resp = self.client.post(f"/api/sentiment/analyse/{article_id}")
        self.assertEqual(resp.status_code, 400)

        conn = get_connection(self.db_path)
        try:
            count = conn.execute(
                "SELECT COUNT(*) FROM sentiment_results WHERE article_id = ?;",
                (article_id,),
            ).fetchone()[0]
            self.assertEqual(count, 0)
        finally:
            conn.close()

    def test_get_article_history_newest_first_empty_and_404(self) -> None:
        article_id = self._insert_article(article_url="https://example.com/tcs-hist")
        empty_article_id = self._insert_article(
            symbol="INFY",
            headline="Infosys schedules board meeting",
            article_url="https://example.com/infy-empty",
        )

        # Empty history for existing article
        empty_resp = self.client.get(f"/api/sentiment/article/{empty_article_id}/history")
        self.assertEqual(empty_resp.status_code, 200)
        self.assertEqual(
            empty_resp.json(),
            {"article_id": empty_article_id, "total": 0, "items": []},
        )

        # Nonexistent article -> 404
        missing_resp = self.client.get("/api/sentiment/article/999999/history")
        self.assertEqual(missing_resp.status_code, 404)

        # Two analyses -> newest first
        r1 = SentimentResult(0.7, 0.1, 0.2, "positive", "ProsusAI/finbert")
        r2 = SentimentResult(0.1, 0.2, 0.7, "neutral", "ProsusAI/finbert")
        app.dependency_overrides[get_sentiment_analyzer] = lambda: FakeSentimentAnalyzer(
            results=[r1, r2]
        )
        p1 = self.client.post(f"/api/sentiment/analyse/{article_id}").json()
        p2 = self.client.post(f"/api/sentiment/analyse/{article_id}").json()

        hist_resp = self.client.get(f"/api/sentiment/article/{article_id}/history")
        self.assertEqual(hist_resp.status_code, 200)
        hist = hist_resp.json()
        self.assertEqual(hist["article_id"], article_id)
        self.assertEqual(hist["total"], 2)
        self.assertEqual([item["id"] for item in hist["items"]], [p2["id"], p1["id"]])

    def test_list_sentiment_results_joins_filters_and_paginates(self) -> None:
        tcs_id = self._insert_article(
            symbol="TCS",
            headline="TCS wins European cloud contract",
            article_url="https://example.com/tcs-list",
        )
        infy_id = self._insert_article(
            symbol="INFY",
            headline="Infosys expands AI engineering hub",
            article_url="https://example.com/infy-list",
        )
        hdfc_id = self._insert_article(
            symbol="HDFCBANK",
            headline="HDFC Bank updates lending rates",
            article_url="https://example.com/hdfc-list",
        )

        for aid in (tcs_id, infy_id, hdfc_id):
            resp = self.client.post(f"/api/sentiment/analyse/{aid}")
            self.assertEqual(resp.status_code, 200)

        # Full list + joined metadata
        all_resp = self.client.get("/api/sentiment")
        self.assertEqual(all_resp.status_code, 200)
        all_body = all_resp.json()
        self.assertEqual(all_body["total"], 3)
        self.assertEqual(all_body["limit"], 20)
        self.assertEqual(all_body["offset"], 0)
        self.assertEqual(len(all_body["items"]), 3)
        self.assertIn("headline", all_body["items"][0])
        self.assertIn("company_symbol", all_body["items"][0])
        self.assertIn("company_name", all_body["items"][0])

        # Case-insensitive symbol filter
        tcs_resp = self.client.get("/api/sentiment?symbol=tcs")
        self.assertEqual(tcs_resp.status_code, 200)
        tcs_body = tcs_resp.json()
        self.assertEqual(tcs_body["total"], 1)
        self.assertEqual(tcs_body["items"][0]["company_symbol"], "TCS")
        self.assertEqual(tcs_body["items"][0]["company_name"], "TCS")
        self.assertEqual(
            tcs_body["items"][0]["headline"], "TCS wins European cloud contract"
        )

        # Pagination
        page1 = self.client.get("/api/sentiment?limit=2&offset=0").json()
        page2 = self.client.get("/api/sentiment?limit=2&offset=2").json()
        self.assertEqual(page1["total"], 3)
        self.assertEqual(len(page1["items"]), 2)
        self.assertEqual(page2["total"], 3)
        self.assertEqual(len(page2["items"]), 1)
        self.assertNotEqual(page1["items"][0]["id"], page2["items"][0]["id"])

    def test_list_sentiment_rejects_blank_symbol_and_invalid_pagination(self) -> None:
        blank_symbol = self.client.get("/api/sentiment?symbol=%20%20")
        self.assertEqual(blank_symbol.status_code, 400)

        bad_limit_low = self.client.get("/api/sentiment?limit=0")
        self.assertEqual(bad_limit_low.status_code, 422)

        bad_limit_high = self.client.get("/api/sentiment?limit=101")
        self.assertEqual(bad_limit_high.status_code, 422)

        bad_offset = self.client.get("/api/sentiment?offset=-1")
        self.assertEqual(bad_offset.status_code, 422)


if __name__ == "__main__":
    unittest.main()
