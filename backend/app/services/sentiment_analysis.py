"""FinBERT financial sentiment analysis service for MarketMosaic.

Note:
    FinBERT outputs financial tone probabilities (positive, negative, neutral)
    for financial text. These scores are NOT truthfulness, factual accuracy, or
    misinformation probabilities.
"""

from collections.abc import Sequence
from dataclasses import dataclass
import threading

import torch
from transformers import AutoModelForSequenceClassification, AutoTokenizer

DEFAULT_MODEL_NAME: str = "ProsusAI/finbert"
MAX_SEQUENCE_LENGTH: int = 512
EXPECTED_LABELS: frozenset[str] = frozenset({"positive", "negative", "neutral"})


@dataclass(frozen=True)
class SentimentResult:
    """Immutable sentiment prediction output from FinBERT."""

    positive_score: float
    negative_score: float
    neutral_score: float
    predicted_sentiment: str
    model_name: str


def _prepare_input_text(headline: str, content: str | None = None) -> str:
    """Validate headline and combine it with optional article content."""
    if not isinstance(headline, str) or not headline.strip():
        raise ValueError("Headline must be a non-empty string.")

    cleaned_headline = headline.strip()
    if content is None:
        return cleaned_headline

    if not isinstance(content, str):
        raise ValueError("Content must be a string or None.")

    cleaned_content = content.strip()
    if not cleaned_content:
        return cleaned_headline

    return f"{cleaned_headline}\n\n{cleaned_content}"


def _parse_label_index(raw_idx: object, model_name: str) -> int:
    """Parse a non-negative integer class index from model.config.id2label."""
    if isinstance(raw_idx, bool):
        raise RuntimeError(
            f"Model '{model_name}' has invalid boolean label index in config.id2label."
        )
    if isinstance(raw_idx, int):
        idx = raw_idx
    elif isinstance(raw_idx, str) and raw_idx.strip().isdigit():
        idx = int(raw_idx.strip())
    else:
        raise RuntimeError(
            f"Model '{model_name}' has invalid label index {raw_idx!r} in config.id2label."
        )

    if idx < 0:
        raise RuntimeError(
            f"Model '{model_name}' has negative label index {idx} in config.id2label."
        )
    return idx


def _validate_model_config(model: object, model_name: str) -> tuple[dict[str, int], int]:
    """Validate num_labels and id2label mapping on a loaded Hugging Face model."""
    config = getattr(model, "config", None)
    num_labels = getattr(config, "num_labels", None)
    if isinstance(num_labels, bool) or not isinstance(num_labels, int) or num_labels <= 0:
        raise RuntimeError(
            f"Model '{model_name}' does not define a valid positive config.num_labels."
        )

    id2label = getattr(config, "id2label", None)
    if not isinstance(id2label, dict) or not id2label:
        raise RuntimeError(
            f"Model '{model_name}' does not define a valid config.id2label mapping."
        )

    label_indices: dict[str, int] = {}
    seen_indices: set[int] = set()
    for raw_idx, raw_label in id2label.items():
        idx = _parse_label_index(raw_idx, model_name)
        label = str(raw_label).strip().lower()
        if label in label_indices:
            raise RuntimeError(
                f"Model '{model_name}' defines duplicate label '{label}' in config.id2label."
            )
        if idx in seen_indices:
            raise RuntimeError(
                f"Model '{model_name}' defines duplicate index {idx} in config.id2label."
            )
        seen_indices.add(idx)
        label_indices[label] = idx

    missing_labels = sorted(EXPECTED_LABELS - set(label_indices.keys()))
    if missing_labels:
        raise RuntimeError(
            f"Model '{model_name}' is missing expected sentiment labels: "
            f"{', '.join(missing_labels)}."
        )

    for label in EXPECTED_LABELS:
        idx = label_indices[label]
        if idx < 0 or idx >= num_labels:
            raise RuntimeError(
                f"Model '{model_name}' label '{label}' index {idx} is out of range "
                f"for num_labels={num_labels}."
            )

    return label_indices, num_labels


class FinBERTSentimentAnalyzer:
    """Thread-safe, lazy-loading CPU sentiment analyzer backed by FinBERT."""

    def __init__(
        self,
        model_name: str = DEFAULT_MODEL_NAME,
        max_length: int = MAX_SEQUENCE_LENGTH,
    ) -> None:
        """Configure the analyzer without loading model weights yet."""
        if not isinstance(model_name, str) or not model_name.strip():
            raise ValueError("model_name must be a non-empty string.")
        if (
            isinstance(max_length, bool)
            or not isinstance(max_length, int)
            or max_length <= 0
            or max_length > MAX_SEQUENCE_LENGTH
        ):
            raise ValueError(
                f"max_length must be an integer between 1 and {MAX_SEQUENCE_LENGTH}, "
                f"got {max_length!r}."
            )

        self.model_name: str = model_name.strip()
        self.max_length: int = max_length
        self._load_lock = threading.Lock()
        self._tokenizer = None
        self._model = None
        self._label_indices: dict[str, int] | None = None
        self._num_labels: int | None = None

    def _load_model(self) -> None:
        """Lazily load and cache the FinBERT tokenizer and CPU model thread-safely."""
        if (
            self._tokenizer is not None
            and self._model is not None
            and self._label_indices is not None
            and self._num_labels is not None
        ):
            return

        with self._load_lock:
            if (
                self._tokenizer is not None
                and self._model is not None
                and self._label_indices is not None
                and self._num_labels is not None
            ):
                return

            try:
                tokenizer = AutoTokenizer.from_pretrained(self.model_name)
                model = AutoModelForSequenceClassification.from_pretrained(
                    self.model_name
                )
                model.to("cpu")
                model.eval()
            except Exception as exc:
                raise RuntimeError(
                    f"Failed to load FinBERT model '{self.model_name}': {exc}"
                ) from exc

            label_indices, num_labels = _validate_model_config(model, self.model_name)

            # Assign cached state only after loading and validation succeed completely.
            self._tokenizer = tokenizer
            self._model = model
            self._label_indices = label_indices
            self._num_labels = num_labels

    def _validate_logits_and_softmax(
        self,
        outputs: object,
        expected_batch_size: int,
    ) -> torch.Tensor:
        """Validate logits shape and return finite softmax probabilities."""
        assert self._num_labels is not None
        logits = getattr(outputs, "logits", None)
        if not isinstance(logits, torch.Tensor):
            raise RuntimeError(
                f"Model '{self.model_name}' returned invalid output without logits tensor."
            )
        expected_shape = (expected_batch_size, self._num_labels)
        if tuple(logits.shape) != expected_shape:
            raise RuntimeError(
                f"Model '{self.model_name}' returned logits with shape "
                f"{tuple(logits.shape)}, expected {expected_shape}."
            )
        if not bool(torch.isfinite(logits).all().item()):
            raise RuntimeError(
                f"Model '{self.model_name}' produced non-finite logits."
            )

        probs = torch.softmax(logits, dim=-1)
        if not bool(torch.isfinite(probs).all().item()):
            raise RuntimeError(
                f"Model '{self.model_name}' produced non-finite probabilities."
            )
        return probs

    def _probs_to_result(self, probs: torch.Tensor) -> SentimentResult:
        """Map a 1D softmax probability tensor into a SentimentResult via id2label."""
        assert self._label_indices is not None
        scores = {
            label: float(probs[self._label_indices[label]].item())
            for label in EXPECTED_LABELS
        }
        predicted = max(scores.items(), key=lambda item: item[1])[0]
        return SentimentResult(
            positive_score=scores["positive"],
            negative_score=scores["negative"],
            neutral_score=scores["neutral"],
            predicted_sentiment=predicted,
            model_name=self.model_name,
        )

    def analyze(self, headline: str, content: str | None = None) -> SentimentResult:
        """Analyze sentiment for a single headline and optional article content."""
        text = _prepare_input_text(headline, content)
        self._load_model()
        assert self._tokenizer is not None and self._model is not None

        try:
            encoded = self._tokenizer(
                text,
                truncation=True,
                max_length=self.max_length,
                return_tensors="pt",
            )
            inputs = {key: tensor.to("cpu") for key, tensor in encoded.items()}
            with torch.inference_mode():
                outputs = self._model(**inputs)
        except Exception as exc:
            raise RuntimeError(
                f"FinBERT inference failed for model '{self.model_name}': {exc}"
            ) from exc

        probs_batch = self._validate_logits_and_softmax(outputs, expected_batch_size=1)
        return self._probs_to_result(probs_batch[0])

    def analyze_batch(
        self,
        items: Sequence[tuple[str, str | None]],
    ) -> list[SentimentResult]:
        """Analyze a sequence of ``(headline, content)`` pairs in one padded batch."""
        if not items:
            return []

        texts = [_prepare_input_text(headline, content) for headline, content in items]
        self._load_model()
        assert self._tokenizer is not None and self._model is not None

        try:
            encoded = self._tokenizer(
                texts,
                padding=True,
                truncation=True,
                max_length=self.max_length,
                return_tensors="pt",
            )
            inputs = {key: tensor.to("cpu") for key, tensor in encoded.items()}
            with torch.inference_mode():
                outputs = self._model(**inputs)
        except Exception as exc:
            raise RuntimeError(
                f"FinBERT batch inference failed for model '{self.model_name}': {exc}"
            ) from exc

        probs_batch = self._validate_logits_and_softmax(
            outputs, expected_batch_size=len(texts)
        )
        return [self._probs_to_result(row) for row in probs_batch]
