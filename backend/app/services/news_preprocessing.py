"""Pure preprocessing and validation for external financial news articles.

This module is intentionally decoupled from external HTTP providers (such as
GNews), SQLite persistence, and FastAPI routing. It validates mandatory fields,
cleans HTML/whitespace artefacts without altering provenance (URLs or publisher
names), normalizes valid ISO-8601 publication timestamps to UTC, and separates
valid records from rejected records with explicit reasons.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
import html
import re
from typing import Any
from urllib.parse import urlsplit

ALLOWED_URL_SCHEMES: frozenset[str] = frozenset({"http", "https"})
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_WHITESPACE_RE = re.compile(r"\s+")


@dataclass(frozen=True)
class ValidatedNewsArticle:
    """Cleaned, validated news article ready for deduplication and SQLite storage."""

    company_id: int | None
    company_symbol: str | None
    headline: str
    description: str | None
    content: str | None
    stored_content: str | None
    publisher: str | None
    article_url: str
    published_at: str | None


@dataclass(frozen=True)
class RejectedNewsArticle:
    """Details for a single news record rejected during preprocessing."""

    index: int
    headline: str | None
    article_url: str | None
    reason: str


@dataclass(frozen=True)
class NewsPreprocessingResult:
    """Batch preprocessing summary separating valid and rejected articles."""

    total_received: int
    valid_articles: tuple[ValidatedNewsArticle, ...]
    rejected_articles: tuple[RejectedNewsArticle, ...]

    @property
    def valid_count(self) -> int:
        return len(self.valid_articles)

    @property
    def rejected_count(self) -> int:
        return len(self.rejected_articles)


def clean_text(raw_text: Any) -> str | None:
    """Strip HTML artefacts and normalize repeated whitespace in editorial text."""
    if not isinstance(raw_text, str):
        return None
    unescaped = html.unescape(raw_text)
    without_tags = _HTML_TAG_RE.sub(" ", unescaped)
    normalized = _WHITESPACE_RE.sub(" ", without_tags).strip()
    return normalized or None


def clean_publisher(raw_publisher: Any) -> str | None:
    """Normalize optional publisher attribution without inventing a placeholder."""
    if not isinstance(raw_publisher, str):
        return None
    unescaped = html.unescape(raw_publisher)
    normalized = _WHITESPACE_RE.sub(" ", unescaped).strip()
    return normalized or None


def validate_article_url(raw_url: Any) -> str:
    """Validate an HTTP/HTTPS article URL while preserving its original value."""
    if not isinstance(raw_url, str) or not raw_url.strip():
        raise ValueError("Missing or empty article URL.")

    candidate = raw_url.strip()
    if any(ch.isspace() for ch in candidate):
        raise ValueError("Article URL must not contain whitespace.")

    parsed = urlsplit(candidate)
    scheme = parsed.scheme.lower()
    if scheme not in ALLOWED_URL_SCHEMES:
        raise ValueError(
            f"Unsupported URL scheme '{parsed.scheme or 'none'}'; only HTTP and HTTPS are allowed."
        )
    if not parsed.netloc or "." not in parsed.netloc.split(":")[0]:
        raise ValueError("Malformed article URL: missing valid host.")

    return candidate


def normalize_published_at(raw_timestamp: Any) -> str | None:
    """Parse an ISO-8601 timestamp and normalize it to UTC (`YYYY-MM-DDTHH:MM:SSZ`).

    Missing or blank timestamps remain `None` (never replaced with current time).
    Malformed or non-ISO strings raise `ValueError`.
    """
    if raw_timestamp is None:
        return None
    if not isinstance(raw_timestamp, str):
        raise ValueError("Publication timestamp must be an ISO-8601 string or None.")

    cleaned = raw_timestamp.strip()
    if not cleaned:
        return None

    iso_candidate = f"{cleaned[:-1]}+00:00" if cleaned.endswith(("Z", "z")) else cleaned
    try:
        parsed = datetime.fromisoformat(iso_candidate)
    except ValueError as exc:
        raise ValueError(
            f"Invalid ISO-8601 publication timestamp: {raw_timestamp!r}."
        ) from exc

    if parsed.tzinfo is None:
        utc_dt = parsed.replace(tzinfo=timezone.utc)
    else:
        utc_dt = parsed.astimezone(timezone.utc)

    return utc_dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def build_stored_content(
    description: str | None,
    content: str | None,
) -> str | None:
    """Combine available cleaned description and content snippet without fabrication."""
    if description and content:
        if description == content or content.startswith(description):
            return content
        if description.startswith(content):
            return description
        return f"{description}\n\n{content}"
    return content or description or None


def _extract_raw_fields(raw_article: Any) -> Mapping[str, Any]:
    """Normalize a mapping or attribute-bearing object into a field dictionary."""
    if isinstance(raw_article, Mapping):
        return raw_article
    if hasattr(raw_article, "__dict__"):
        return {
            "title": getattr(raw_article, "title", getattr(raw_article, "headline", None)),
            "url": getattr(raw_article, "url", getattr(raw_article, "article_url", None)),
            "description": getattr(raw_article, "description", None),
            "content": getattr(raw_article, "content", None),
            "published_at": getattr(
                raw_article,
                "published_at",
                getattr(raw_article, "publishedAt", None),
            ),
            "publisher": getattr(
                raw_article,
                "publisher",
                getattr(raw_article, "source_name", None),
            ),
        }
    raise ValueError("Malformed article record: expected mapping or article object.")


def preprocess_article(
    raw_article: Any,
    company_id: int | None = None,
    company_symbol: str | None = None,
) -> ValidatedNewsArticle:
    """Validate and clean a single raw article record."""
    fields = _extract_raw_fields(raw_article)

    headline = clean_text(fields.get("headline", fields.get("title")))
    if not headline:
        raise ValueError("Missing or empty headline.")

    article_url = validate_article_url(fields.get("article_url", fields.get("url")))

    description = clean_text(fields.get("description"))
    content = clean_text(fields.get("content"))
    stored_content = build_stored_content(description, content)

    raw_publisher = fields.get("publisher", fields.get("source_name"))
    if raw_publisher is None and isinstance(fields.get("source"), Mapping):
        raw_publisher = fields["source"].get("name")
    publisher = clean_publisher(raw_publisher)

    raw_published = fields.get("published_at", fields.get("publishedAt"))
    published_at = normalize_published_at(raw_published)

    normalized_symbol = (
        company_symbol.strip().upper()
        if isinstance(company_symbol, str) and company_symbol.strip()
        else None
    )

    return ValidatedNewsArticle(
        company_id=company_id,
        company_symbol=normalized_symbol,
        headline=headline,
        description=description,
        content=content,
        stored_content=stored_content,
        publisher=publisher,
        article_url=article_url,
        published_at=published_at,
    )


def preprocess_articles(
    raw_articles: Sequence[Any],
    company_id: int | None = None,
    company_symbol: str | None = None,
) -> NewsPreprocessingResult:
    """Validate a batch of raw articles, isolating malformed items safely."""
    valid: list[ValidatedNewsArticle] = []
    rejected: list[RejectedNewsArticle] = []

    for idx, item in enumerate(raw_articles):
        headline_preview: str | None = None
        url_preview: str | None = None
        if isinstance(item, Mapping):
            raw_h = item.get("headline", item.get("title"))
            raw_u = item.get("article_url", item.get("url"))
            headline_preview = clean_text(raw_h)
            url_preview = raw_u.strip() if isinstance(raw_u, str) and raw_u.strip() else None
        elif hasattr(item, "__dict__"):
            raw_h = getattr(item, "title", getattr(item, "headline", None))
            raw_u = getattr(item, "url", getattr(item, "article_url", None))
            headline_preview = clean_text(raw_h)
            url_preview = raw_u.strip() if isinstance(raw_u, str) and raw_u.strip() else None

        try:
            validated = preprocess_article(
                item,
                company_id=company_id,
                company_symbol=company_symbol,
            )
            valid.append(validated)
        except ValueError as exc:
            rejected.append(
                RejectedNewsArticle(
                    index=idx,
                    headline=headline_preview,
                    article_url=url_preview,
                    reason=str(exc),
                )
            )

    return NewsPreprocessingResult(
        total_received=len(raw_articles),
        valid_articles=tuple(valid),
        rejected_articles=tuple(rejected),
    )
