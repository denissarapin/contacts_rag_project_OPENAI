from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Literal

IntentKind = Literal["list_all", "phone", "city", "keyword"]
AttributeKind = Literal["phone", "city", "status", "job", "seniority"]


_CITY_ALIASES: dict[str, tuple[str, ...]] = {
    "new york": ("new york", "nyc"),
    "san francisco": ("san francisco", "sf"),
    "los angeles": ("los angeles", "la"),
    "saint petersburg": ("saint petersburg", "st petersburg"),
}

_LIST_ALL_PATTERNS = tuple(
    re.compile(p, re.I)
    for p in (
        r"list\s+all",
        r"show\s+all",
        r"all\s+contacts",
    )
)
_LIST_LIKE_PATTERNS = tuple(
    re.compile(p, re.I)
    for p in (
        r"\b(which|who|show|list)\b",
        r"\b(contacts?)\b",
        r"\b(all)\b",
        r"\b(work|live|with)\b",
    )
)

_PHONE_RE = re.compile(r"\+?\d[\d\s\-().]{5,}\d")

_CITY_PATTERNS = [
    re.compile(r"in\s+city\s+(.+?)(?:\?|$)", re.I),
    re.compile(r"in\s+(.+?)(?:\?|$)", re.I),
    re.compile(r"from\s+(.+?)(?:\?|$)", re.I),
    re.compile(r"contacts?\s+in\s+(.+?)(?:\?|$)", re.I),
]

_PAGE_RE = re.compile(r"(?:page\s+)(\d+)", re.I)
_FOLLOWUP_PRONOUN_RE = re.compile(
    r"\b(his|her|him|he|she|them|their)\b",
    re.I,
)
_PHONE_ATTR_RE = re.compile(r"\b(phone|number)\b", re.I)
_CITY_ATTR_RE = re.compile(r"\b(city|location|live)\b", re.I)
_STATUS_ATTR_RE = re.compile(r"\b(status)\b", re.I)
_JOB_ATTR_RE = re.compile(r"\b(job|occupation|work|role)\b", re.I)
_SENIORITY_ATTR_RE = re.compile(r"\b(seniority|level|junior|middle|senior)\b", re.I)
_NAME_TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z\-']{1,}")

_CITY_FRAGMENT_NORMALIZE: dict[str, str] = {
    "st petersburg": "saint petersburg",
    "nyc": "new york",
    "sf": "san francisco",
    "la": "los angeles",
}
_STATUS_ALIASES: dict[str, tuple[str, ...]] = {
    "new": ("new",),
    "in progress": ("in progress",),
    "lost": ("lost",),
    "outdated": ("outdated",),
}


@dataclass
class RAGIntent:
    kind: IntentKind
    attribute: AttributeKind | None = None
    city_terms: tuple[str, ...] | None = None
    phone_digits: str | None = None
    prefer_list: bool = False
    list_page: int = 1
    list_total: int | None = None


@dataclass
class DialogueState:
    active_contact_id: int | None = None
    active_contact_name: str | None = None


@dataclass
class EntityAwareRAGResult:
    rag_block: str | None
    dialogue_state: DialogueState
    clarification: str | None = None
    answer_mode: Literal["entity", "list"] = "entity"
    telemetry: dict[str, Any] | None = None
