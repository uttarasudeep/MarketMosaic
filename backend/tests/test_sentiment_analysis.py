"""Isolated unit tests for the MarketMosaic FinBERT sentiment analysis service.

All tests mock Hugging Face model/tokenizer loading so they run deterministically
on CPU without network access or loading real model weights.
"""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import torch

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.services.sentiment_analysis import (
    DEFAULT_MODEL_NAME,
    FinBERTSentimentAnalyzer,
    SentimentResult,
)


class FakeTokenizer:
    """Lightweight fake tokenizer returning CPU PyTorch tensor dicts."""

    def __init__(self) -> None:
        self.calls: list[dict] = []

    def __call__(
        self,
        texts: str | list[str],
        padding: bool = False,
        truncation: bool = True,
        max_length: int = 512,
        return_tensors: str = "pt",
    ) -> dict[str, torch.Tensor]:
        self.calls.append(
            {
                "texts": texts,
                "padding": padding,
                "truncation": truncation,
                "max_length": max_length,
                "return_tensors": return_tensors,
            }
        )
        batch_size = 1 if isinstance(texts, str) else len(texts)
        return {
            "input_ids": torch.ones((batch_size, 4), dtype=torch.long),
            "attention_mask": torch.ones((batch_size, 4), dtype=torch.long),
        }


class FakeFinBERTModel:
    """Lightweight fake sequence classification model with deterministic logits."""

    def __init__(
        self,
        logits_factory,
        id2label: dict | None = None,
        num_labels: int = 3,
    ) -> None:
        self._logits_factory = logits_factory
        self.config = SimpleNamespace(
            id2label=id2label
            if id2label is not None
            else {0: "positive", 1: "negative", 2: "neutral"},
            num_labels=num_labels,
        )
        self.to_calls: list[str] = []
        self.eval_called: bool = False
        self.forward_calls: int = 0

    def to(self, device: str):
        self.to_calls.append(device)
        return self

    def eval(self):
        self.eval_called = True
        return self

    def __call__(self, **inputs) -> SimpleNamespace:
        self.forward_calls += 1
        batch_size = inputs["input_ids"].shape[0]
        return SimpleNamespace(logits=self._logits_factory(batch_size))


class SentimentAnalysisTests(unittest.TestCase):
    """Unit tests for FinBERTSentimentAnalyzer with mocked Hugging Face loaders."""

    def test_constructor_does_not_load_model(self) -> None:
        with (
            patch(
                "app.services.sentiment_analysis.AutoTokenizer.from_pretrained"
            ) as mock_tok,
            patch(
                "app.services.sentiment_analysis.AutoModelForSequenceClassification.from_pretrained"
            ) as mock_model,
        ):
            analyzer = FinBERTSentimentAnalyzer()
            self.assertEqual(analyzer.model_name, DEFAULT_MODEL_NAME)
            mock_tok.assert_not_called()
            mock_model.assert_not_called()

    def test_max_length_rejects_booleans_and_invalid_bounds(self) -> None:
        with self.assertRaises(ValueError):
            FinBERTSentimentAnalyzer(max_length=True)  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            FinBERTSentimentAnalyzer(max_length=0)
        with self.assertRaises(ValueError):
            FinBERTSentimentAnalyzer(max_length=513)

    def test_empty_or_whitespace_headline_is_rejected(self) -> None:
        analyzer = FinBERTSentimentAnalyzer()
        for bad_headline in ("", "   ", "\n\t"):
            with self.assertRaises(ValueError):
                analyzer.analyze(bad_headline)

    def test_invalid_content_type_is_rejected(self) -> None:
        analyzer = FinBERTSentimentAnalyzer()
        with self.assertRaises(ValueError):
            analyzer.analyze("Valid headline", content=12345)  # type: ignore[arg-type]

    def test_empty_optional_content_is_handled(self) -> None:
        fake_tok = FakeTokenizer()
        fake_model = FakeFinBERTModel(
            logits_factory=lambda _: torch.tensor([[2.0, 0.5, 0.1]])
        )
        with (
            patch(
                "app.services.sentiment_analysis.AutoTokenizer.from_pretrained",
                return_value=fake_tok,
            ),
            patch(
                "app.services.sentiment_analysis.AutoModelForSequenceClassification.from_pretrained",
                return_value=fake_model,
            ),
        ):
            analyzer = FinBERTSentimentAnalyzer()
            result = analyzer.analyze("  Quarterly profit rises  ", content="   ")
            self.assertEqual(fake_tok.calls[0]["texts"], "Quarterly profit rises")
            self.assertEqual(result.predicted_sentiment, "positive")

    def test_lazy_loading_caches_model_and_sets_cpu_eval(self) -> None:
        fake_tok = FakeTokenizer()
        fake_model = FakeFinBERTModel(
            logits_factory=lambda _: torch.tensor([[2.0, 0.5, 0.1]])
        )
        with (
            patch(
                "app.services.sentiment_analysis.AutoTokenizer.from_pretrained",
                return_value=fake_tok,
            ) as mock_tok,
            patch(
                "app.services.sentiment_analysis.AutoModelForSequenceClassification.from_pretrained",
                return_value=fake_model,
            ) as mock_model,
        ):
            analyzer = FinBERTSentimentAnalyzer()
            analyzer.analyze("First headline")
            analyzer.analyze("Second headline", content="Some context")

            mock_tok.assert_called_once_with(DEFAULT_MODEL_NAME)
            mock_model.assert_called_once_with(DEFAULT_MODEL_NAME)
            self.assertEqual(fake_model.to_calls, ["cpu"])
            self.assertTrue(fake_model.eval_called)
            self.assertEqual(fake_model.forward_calls, 2)

    def test_id2label_non_standard_ordering_and_score_sum(self) -> None:
        # Deliberately swap class order: 0=neutral, 1=positive, 2=negative
        fake_tok = FakeTokenizer()
        fake_model = FakeFinBERTModel(
            logits_factory=lambda _: torch.tensor([[0.2, 3.0, 1.0]]),
            id2label={0: "neutral", 1: "positive", 2: "negative"},
            num_labels=3,
        )
        with (
            patch(
                "app.services.sentiment_analysis.AutoTokenizer.from_pretrained",
                return_value=fake_tok,
            ),
            patch(
                "app.services.sentiment_analysis.AutoModelForSequenceClassification.from_pretrained",
                return_value=fake_model,
            ),
        ):
            analyzer = FinBERTSentimentAnalyzer()
            result = analyzer.analyze("Revenue beats estimates")

            self.assertIsInstance(result, SentimentResult)
            self.assertEqual(result.predicted_sentiment, "positive")
            self.assertGreater(result.positive_score, result.negative_score)
            self.assertGreater(result.negative_score, result.neutral_score)
            total = result.positive_score + result.negative_score + result.neutral_score
            self.assertAlmostEqual(total, 1.0, places=6)

    def test_missing_expected_labels_rejected_and_leaves_no_partial_state(self) -> None:
        fake_tok = FakeTokenizer()
        fake_model = FakeFinBERTModel(
            logits_factory=lambda _: torch.tensor([[1.0, 0.5]]),
            id2label={0: "positive", 1: "negative"},
            num_labels=2,
        )
        with (
            patch(
                "app.services.sentiment_analysis.AutoTokenizer.from_pretrained",
                return_value=fake_tok,
            ),
            patch(
                "app.services.sentiment_analysis.AutoModelForSequenceClassification.from_pretrained",
                return_value=fake_model,
            ),
        ):
            analyzer = FinBERTSentimentAnalyzer()
            with self.assertRaises(RuntimeError) as ctx:
                analyzer.analyze("Headline")
            self.assertIn("neutral", str(ctx.exception))
            self.assertIsNone(analyzer._tokenizer)
            self.assertIsNone(analyzer._model)

    def test_duplicate_or_invalid_label_indices_rejected(self) -> None:
        for bad_id2label in (
            {0: "positive", 1: "positive", 2: "neutral"},
            {True: "positive", 1: "negative", 2: "neutral"},
            {-1: "positive", 1: "negative", 2: "neutral"},
        ):
            fake_tok = FakeTokenizer()
            fake_model = FakeFinBERTModel(
                logits_factory=lambda _: torch.tensor([[1.0, 1.0, 1.0]]),
                id2label=bad_id2label,
                num_labels=3,
            )
            with (
                patch(
                    "app.services.sentiment_analysis.AutoTokenizer.from_pretrained",
                    return_value=fake_tok,
                ),
                patch(
                    "app.services.sentiment_analysis.AutoModelForSequenceClassification.from_pretrained",
                    return_value=fake_model,
                ),
            ):
                analyzer = FinBERTSentimentAnalyzer()
                with self.assertRaises(RuntimeError):
                    analyzer.analyze("Headline")

    def test_out_of_range_label_indices_rejected(self) -> None:
        fake_tok = FakeTokenizer()
        fake_model = FakeFinBERTModel(
            logits_factory=lambda _: torch.tensor([[1.0, 1.0, 1.0]]),
            id2label={0: "positive", 1: "negative", 3: "neutral"},
            num_labels=3,
        )
        with (
            patch(
                "app.services.sentiment_analysis.AutoTokenizer.from_pretrained",
                return_value=fake_tok,
            ),
            patch(
                "app.services.sentiment_analysis.AutoModelForSequenceClassification.from_pretrained",
                return_value=fake_model,
            ),
        ):
            analyzer = FinBERTSentimentAnalyzer()
            with self.assertRaises(RuntimeError) as ctx:
                analyzer.analyze("Headline")
            self.assertIn("out of range", str(ctx.exception))

    def test_incorrect_model_output_shape_rejected(self) -> None:
        fake_tok = FakeTokenizer()
        fake_model = FakeFinBERTModel(
            logits_factory=lambda _: torch.tensor([[1.0, 2.0]]),  # wrong shape (1, 2)
            num_labels=3,
        )
        with (
            patch(
                "app.services.sentiment_analysis.AutoTokenizer.from_pretrained",
                return_value=fake_tok,
            ),
            patch(
                "app.services.sentiment_analysis.AutoModelForSequenceClassification.from_pretrained",
                return_value=fake_model,
            ),
        ):
            analyzer = FinBERTSentimentAnalyzer()
            with self.assertRaises(RuntimeError) as ctx:
                analyzer.analyze("Headline")
            self.assertIn("shape", str(ctx.exception))

    def test_non_finite_logits_rejected(self) -> None:
        fake_tok = FakeTokenizer()
        fake_model = FakeFinBERTModel(
            logits_factory=lambda _: torch.tensor([[float("nan"), 1.0, 0.5]])
        )
        with (
            patch(
                "app.services.sentiment_analysis.AutoTokenizer.from_pretrained",
                return_value=fake_tok,
            ),
            patch(
                "app.services.sentiment_analysis.AutoModelForSequenceClassification.from_pretrained",
                return_value=fake_model,
            ),
        ):
            analyzer = FinBERTSentimentAnalyzer()
            with self.assertRaises(RuntimeError) as ctx:
                analyzer.analyze("Headline")
            self.assertIn("non-finite", str(ctx.exception))

    def test_batch_inference_reuses_model_and_returns_expected_results(self) -> None:
        fake_tok = FakeTokenizer()
        fake_model = FakeFinBERTModel(
            logits_factory=lambda _: torch.tensor(
                [
                    [3.0, 0.5, 0.1],  # positive
                    [0.2, 2.5, 0.4],  # negative
                ]
            )
        )
        with (
            patch(
                "app.services.sentiment_analysis.AutoTokenizer.from_pretrained",
                return_value=fake_tok,
            ) as mock_tok,
            patch(
                "app.services.sentiment_analysis.AutoModelForSequenceClassification.from_pretrained",
                return_value=fake_model,
            ) as mock_model,
        ):
            analyzer = FinBERTSentimentAnalyzer()
            results = analyzer.analyze_batch(
                [
                    ("Strong earnings growth", "Margins expanded."),
                    ("Regulatory fine imposed", None),
                ]
            )
            self.assertEqual(len(results), 2)
            self.assertEqual(results[0].predicted_sentiment, "positive")
            self.assertEqual(results[1].predicted_sentiment, "negative")
            self.assertTrue(fake_tok.calls[0]["padding"])
            mock_tok.assert_called_once()
            mock_model.assert_called_once()

    def test_empty_batch_returns_empty_list_without_loading_model(self) -> None:
        with (
            patch(
                "app.services.sentiment_analysis.AutoTokenizer.from_pretrained"
            ) as mock_tok,
            patch(
                "app.services.sentiment_analysis.AutoModelForSequenceClassification.from_pretrained"
            ) as mock_model,
        ):
            analyzer = FinBERTSentimentAnalyzer()
            self.assertEqual(analyzer.analyze_batch([]), [])
            mock_tok.assert_not_called()
            mock_model.assert_not_called()

    def test_batch_validation_rejects_invalid_items_before_loading(self) -> None:
        with (
            patch(
                "app.services.sentiment_analysis.AutoTokenizer.from_pretrained"
            ) as mock_tok,
            patch(
                "app.services.sentiment_analysis.AutoModelForSequenceClassification.from_pretrained"
            ) as mock_model,
        ):
            analyzer = FinBERTSentimentAnalyzer()
            with self.assertRaises(ValueError):
                analyzer.analyze_batch([("Valid", None), ("   ", "Bad")])
            mock_tok.assert_not_called()
            mock_model.assert_not_called()

    def test_model_loading_error_is_wrapped_with_cause(self) -> None:
        root_cause = OSError("Local cache missing")
        with patch(
            "app.services.sentiment_analysis.AutoTokenizer.from_pretrained",
            side_effect=root_cause,
        ):
            analyzer = FinBERTSentimentAnalyzer()
            with self.assertRaises(RuntimeError) as ctx:
                analyzer.analyze("Headline")
            self.assertIn("Failed to load FinBERT model", str(ctx.exception))
            self.assertIs(ctx.exception.__cause__, root_cause)
            self.assertIsNone(analyzer._tokenizer)
            self.assertIsNone(analyzer._model)

    def test_inference_error_is_wrapped_with_cause(self) -> None:
        fake_tok = FakeTokenizer()
        root_cause = ValueError("Tensor mismatch")

        class BrokenModel(FakeFinBERTModel):
            def __call__(self, **inputs):
                raise root_cause

        broken_model = BrokenModel(logits_factory=lambda _: torch.tensor([[1.0, 1.0, 1.0]]))
        with (
            patch(
                "app.services.sentiment_analysis.AutoTokenizer.from_pretrained",
                return_value=fake_tok,
            ),
            patch(
                "app.services.sentiment_analysis.AutoModelForSequenceClassification.from_pretrained",
                return_value=broken_model,
            ),
        ):
            analyzer = FinBERTSentimentAnalyzer()
            with self.assertRaises(RuntimeError) as ctx:
                analyzer.analyze("Headline")
            self.assertIn("FinBERT inference failed", str(ctx.exception))
            self.assertIs(ctx.exception.__cause__, root_cause)

    def test_concurrent_first_use_loads_model_only_once(self) -> None:
        fake_tok = FakeTokenizer()
        fake_model = FakeFinBERTModel(
            logits_factory=lambda _: torch.tensor([[2.0, 0.5, 0.1]])
        )
        load_count = 0
        count_lock = threading.Lock()

        def slow_model_loader(_name: str):
            nonlocal load_count
            time.sleep(0.05)
            with count_lock:
                load_count += 1
            return fake_model

        with (
            patch(
                "app.services.sentiment_analysis.AutoTokenizer.from_pretrained",
                return_value=fake_tok,
            ) as mock_tok,
            patch(
                "app.services.sentiment_analysis.AutoModelForSequenceClassification.from_pretrained",
                side_effect=slow_model_loader,
            ),
        ):
            analyzer = FinBERTSentimentAnalyzer()
            barrier = threading.Barrier(6)

            def worker(idx: int) -> SentimentResult:
                barrier.wait()
                return analyzer.analyze(f"Concurrent headline {idx}")

            with ThreadPoolExecutor(max_workers=6) as pool:
                results = list(pool.map(worker, range(6)))

            self.assertEqual(len(results), 6)
            self.assertEqual(load_count, 1)
            mock_tok.assert_called_once()


if __name__ == "__main__":
    unittest.main()
