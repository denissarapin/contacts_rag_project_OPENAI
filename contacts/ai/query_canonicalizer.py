from __future__ import annotations

import re
from dataclasses import dataclass


_NON_ENGLISH_CHAR_RE = re.compile(r"[^\x00-\x7F]")
_SPACE_RE = re.compile(r"\s+")
_ALLOWED_TEXT_RE = re.compile(r"[^a-z0-9\s+@._'?/-]")


@dataclass
class CanonicalQuery:
    original: str
    normalized: str
    is_english: bool
    reason: str | None = None


def canonicalize_query(text: str) -> CanonicalQuery:
    original = (text or "").strip()
    if not original:
        return CanonicalQuery(original=original, normalized="", is_english=True)
    if _NON_ENGLISH_CHAR_RE.search(original):
        return CanonicalQuery(
            original=original,
            normalized="",
            is_english=False,
            reason="Only English input is supported.",
        )
    lowered = original.lower().strip()
    cleaned = _ALLOWED_TEXT_RE.sub(" ", lowered)
    normalized = _SPACE_RE.sub(" ", cleaned).strip()
    return CanonicalQuery(original=original, normalized=normalized, is_english=True)


def english_only_error_message() -> str:
    return (
        "Only English queries are supported in this version. "
        "Please retry in English."
    )
