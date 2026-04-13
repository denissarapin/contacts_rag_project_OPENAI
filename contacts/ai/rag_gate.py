from __future__ import annotations
import re
from django.conf import settings

_SEARCH_STOPWORDS = frozenset(
    {
        "привет",
        "здравствуй",
        "здравствуйте",
        "добрый",
        "день",
        "вечер",
        "утро",
        "пока",
        "спасибо",
        "пожалуйста",
        "извини",
        "извините",
        "ок",
        "окей",
        "да",
        "нет",
        "ага",
        "угу",
        "ладно",
        "хорошо",
        "понятно",
        "спс",
        "bb",
        "bye",
        "hi",
        "hello",
        "hey",
        "thanks",
        "thank",
        "you",
        "pls",
        "please",
        "yes",
        "no",
        "ok",
        "okay",
        "how",
        "are",
        "is",
        "it",
        "what",
        "who",
        "when",
        "where",
        "why",
        "как",
        "дела",
        "что",
        "какие",
        "кто",
        "где",
        "когда",
        "почему",
        "зачем",
        "эй",
        "слушай",
        "слушайте",
    }
)


def search_stopwords() -> frozenset:
    return _SEARCH_STOPWORDS


def filter_meaningful_keyword_terms(terms: list[str]) -> list[str]:
    return [t for t in terms if t.lower() not in _SEARCH_STOPWORDS]


def should_skip_rag_entirely(message: str) -> bool:
    raw = (message or "").strip()
    if not raw:
        return True
    if len(raw) > int(getattr(settings, "RAG_SKIP_RAG_MAX_MESSAGE_LEN", 96)):
        return False
    if any(c.isdigit() for c in raw):
        return False
    tokens = re.findall(r"[\w\d]+", raw, flags=re.UNICODE)
    if not tokens:
        return True
    lowered = [t.lower() for t in tokens]
    if any(len(t) >= 3 and t not in _SEARCH_STOPWORDS for t in lowered):
        return False
    return all(t in _SEARCH_STOPWORDS or len(t) < 2 for t in lowered)
