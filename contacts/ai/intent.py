from __future__ import annotations

import re

from .query_canonicalizer import canonicalize_query
from .rag_types import (
    AttributeKind,
    RAGIntent,
    _CITY_ALIASES,
    _CITY_FRAGMENT_NORMALIZE,
    _CITY_PATTERNS,
    _FOLLOWUP_PRONOUN_RE,
    _LIST_ALL_PATTERNS,
    _LIST_LIKE_PATTERNS,
    _NAME_TOKEN_RE,
    _PAGE_RE,
    _PHONE_ATTR_RE,
    _PHONE_RE,
    _CITY_ATTR_RE,
    _STATUS_ATTR_RE,
    _JOB_ATTR_RE,
    _SENIORITY_ATTR_RE,
    _STATUS_ALIASES,
)

from django.db.models import Q, QuerySet


def _fold_for_alias_key(s: str) -> str:
    t = s.lower().strip()
    t = re.sub(r"\s+", " ", t)
    return t


def translit_cyrillic_to_latin(text: str) -> str:
    return (text or "").lower()


def preprocess_message(text: str) -> str:
    return canonicalize_query(text or "").normalized


def _digits_only(s: str) -> str:
    return re.sub(r"\D", "", s)


def _expand_city_terms(fragment: str) -> tuple[str, ...]:
    raw = preprocess_message(fragment)
    if not raw:
        return ()
    seen: set[str] = set()
    out: list[str] = []
    piece = raw.strip()
    if len(piece) < 2:
        return ()
    key = _fold_for_alias_key(piece)
    variants = _CITY_ALIASES.get(key, ())
    for v in variants:
        v = v.strip()
        if v and v not in seen:
            seen.add(v)
            out.append(v)
    if piece not in seen:
        seen.add(piece)
        out.append(piece)
    return tuple(out)


def _normalize_city_fragment(fragment: str) -> str:
    key = preprocess_message((fragment or "").strip())
    if not key:
        return (fragment or "").strip()
    return _CITY_FRAGMENT_NORMALIZE.get(key, (fragment or "").strip())


def _parse_list_page(norm: str) -> int:
    m = _PAGE_RE.search(norm)
    if m:
        return max(1, int(m.group(1)))
    return 1


def _has_followup_pronoun(norm: str) -> bool:
    if not norm:
        return False
    if _FOLLOWUP_PRONOUN_RE.search(norm):
        return True
    return "about him" in norm or "about her" in norm


def detect_attribute_question(norm: str) -> AttributeKind | None:
    if _PHONE_ATTR_RE.search(norm):
        return "phone"
    if _STATUS_ATTR_RE.search(norm):
        return "status"
    if _CITY_ATTR_RE.search(norm):
        return "city"
    if _JOB_ATTR_RE.search(norm):
        return "job"
    if _SENIORITY_ATTR_RE.search(norm):
        return "seniority"
    return None


def _is_list_like_query(norm: str, attr: AttributeKind | None) -> bool:
    if attr in ("status", "job", "seniority"):
        return True
    score = 0
    for pat in _LIST_LIKE_PATTERNS:
        if pat.search(norm):
            score += 1
    return score >= 2


def _explicit_contact_from_message(base: QuerySet, message: str):
    text = (message or "").strip()
    if not text:
        return None
    tokens = _NAME_TOKEN_RE.findall(text)
    if len(tokens) < 2:
        return None
    for i in range(len(tokens) - 1):
        first = tokens[i]
        last = tokens[i + 1]
        qs = base.filter(first_name__iexact=first, last_name__iexact=last).distinct()
        if qs.count() == 1:
            return qs.first()
    return None


def detect_intent(norm: str, original: str) -> RAGIntent:
    attr = detect_attribute_question(norm)
    if any(p.search(norm) for p in _LIST_ALL_PATTERNS):
        return RAGIntent(
            kind="list_all",
            attribute=attr,
            prefer_list=True,
            list_page=_parse_list_page(norm),
        )

    num_after_word = re.search(
        r"(?:phone|number)\s*(\+?\d[\d\s\-().]{5,})",
        original,
        re.I,
    )
    if num_after_word:
        d = _digits_only(num_after_word.group(1))
        if len(d) >= 9:
            return RAGIntent(
                kind="phone",
                attribute=attr,
                phone_digits=d,
                prefer_list=False,
            )

    phone_match = _PHONE_RE.search(original)
    if phone_match:
        digits = _digits_only(phone_match.group(0))
        if len(digits) >= 9:
            return RAGIntent(
                kind="phone",
                attribute=attr,
                phone_digits=digits,
                prefer_list=False,
            )

    for pat in _CITY_PATTERNS:
        m = pat.search(norm)
        if m:
            frag = m.group(1).strip()
            canon = _normalize_city_fragment(frag)
            terms = _expand_city_terms(canon) or _expand_city_terms(frag)
            if terms:
                return RAGIntent(
                    kind="city",
                    attribute=attr,
                    city_terms=terms,
                    prefer_list=_is_list_like_query(norm, attr),
                )

    if _digits_only(original) and len(_digits_only(original)) >= 9 and not re.search(r"[a-z]{3,}", norm):
        return RAGIntent(
            kind="phone",
            attribute=attr,
            phone_digits=_digits_only(original),
            prefer_list=False,
        )

    return RAGIntent(
        kind="keyword",
        attribute=attr,
        prefer_list=_is_list_like_query(norm, attr),
    )


def _fold_match_key(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").lower()).strip()


def _attribute_constraint_q(
    intent: RAGIntent, norm: str, contact_model
) -> Q | None:
    attr = intent.attribute
    if attr is None:
        return None
    if attr == "status":
        matched: list[str] = []
        for canonical, aliases in _STATUS_ALIASES.items():
            if any(a in norm for a in aliases):
                matched.append(canonical)
        if not matched:
            return None
        q = Q()
        for name in matched:
            q |= Q(status__name__iexact=name)
        return q
    if attr == "seniority":
        levels = [k for k in ("junior", "middle", "senior") if k in norm]
        if not levels:
            return None
        q = Q()
        for level in levels:
            q |= Q(seniority__iexact=level)
        return q
    if attr == "job":
        candidates = [_fold_match_key(v) for v, _ in contact_model.Job.choices]
        norm_folded = _fold_match_key(norm)
        matched = [choice for choice in candidates if choice in norm_folded]
        if not matched:
            return None
        q = Q()
        for value, _ in contact_model.Job.choices:
            if _fold_match_key(value) in matched:
                q |= Q(job__iexact=value)
        return q
    return None


def _requested_statuses(norm: str) -> set[str]:
    out: set[str] = set()
    for canonical, aliases in _STATUS_ALIASES.items():
        if any(alias in norm for alias in aliases):
            out.add(canonical)
    return out


def _requested_seniority(norm: str) -> set[str]:
    return {k for k in ("junior", "middle", "senior") if k in norm}


def _keyword_terms(norm: str, original: str) -> list[str]:
    raw = (original or "").replace(",", " ")
    raw = re.sub(r"[^A-Za-z0-9\s+]", " ", raw, flags=re.UNICODE)
    words = raw.split()
    seen: set[str] = set()
    terms: list[str] = []
    for w in words:
        t = w.strip().lower()
        if len(t) < 2:
            continue
        if t not in seen:
            seen.add(t)
            terms.append(t)
        key = _fold_for_alias_key(t)
        if key in _CITY_ALIASES:
            for v in _CITY_ALIASES[key]:
                vl = v.lower()
                if vl not in seen:
                    seen.add(vl)
                    terms.append(vl)
        if len(terms) >= 14:
            break
    return terms


def _build_city_constraint_q(terms: list[str]) -> Q | None:
    terms = list(terms)
    folded = {_fold_for_alias_key(x) for x in terms}
    if folded & {"new york", "nyc"}:
        for v in _CITY_ALIASES.get("new york", ()):
            if v not in terms:
                terms.append(v)
    if folded & {"saint petersburg", "st petersburg"}:
        for v in _CITY_ALIASES.get("saint petersburg", ()):
            if v not in terms:
                terms.append(v)
    q = Q()
    for t in terms:
        if len(t) >= 2:
            q |= Q(city__icontains=t)
    return q if q.children else None
