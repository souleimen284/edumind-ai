"""Normalization helpers for topic labels and objective answers."""

import re

_WHITESPACE = re.compile(r"\s+")

_TRUE_FALSE_ALIASES = {"true": "true", "vrai": "true", "false": "false", "faux": "false"}


def normalize_text(value: str) -> str:
    """Collapse whitespace, trim, and casefold. Accents are preserved."""
    return _WHITESPACE.sub(" ", value).strip().casefold()


def normalize_topic(topic: str) -> str:
    """Canonical topic key used for storage and per-topic grouping.

    "  Derivatives ", "derivatives" and "DERIVATIVES" all map to "derivatives".
    Synonyms or translations ("dérivées") are intentionally not merged.
    """
    normalized = normalize_text(topic)
    if not normalized:
        raise ValueError("topic must not be empty")
    return normalized


def normalize_true_false(value: str) -> str | None:
    """Map true/false answers (English or French) to "true"/"false", else None."""
    return _TRUE_FALSE_ALIASES.get(normalize_text(value))
