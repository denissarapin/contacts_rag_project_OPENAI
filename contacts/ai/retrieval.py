from __future__ import annotations

import logging
import re
from typing import Any, Literal

from django.conf import settings
from django.db import connection
from django.db.models import Case, IntegerField, Q, QuerySet, Value, When

from .intent import (
    _attribute_constraint_q,
    _build_city_constraint_q,
    _digits_only,
    _expand_city_terms,
    _explicit_contact_from_message,
    _fold_for_alias_key,
    _has_followup_pronoun,
    _keyword_terms,
    _normalize_city_fragment,
    _requested_seniority,
    _requested_statuses,
    detect_attribute_question,
    detect_intent,
    preprocess_message,
)
from .query_canonicalizer import canonicalize_query, english_only_error_message
from .rag_formatter import _format_rag_block_from_rows
from .rag_gate import filter_meaningful_keyword_terms
from .rag_types import (
    _CITY_ALIASES,
    DialogueState,
    EntityAwareRAGResult,
    RAGIntent,
)

logger = logging.getLogger(__name__)


def _debug_log_active_contact(
    event: str,
    *,
    intent: dict[str, Any] | None = None,
    state_before: dict[str, Any] | None = None,
    state_after: dict[str, Any] | None = None,
    retrieved_count: int | None = None,
) -> None:
    if not getattr(settings, "CHAT_DEBUG_STATE", False):
        return
    logger.warning(
        "rag_state_debug event=%s intent=%s state_before=%s state_after=%s retrieved_count=%s",
        event,
        intent,
        state_before,
        state_after,
        retrieved_count,
    )


def _intent_candidate_top_k(intent: RAGIntent) -> int:
    if intent.kind == "phone":
        return int(getattr(settings, "RAG_TOPK_PHONE_CANDIDATES", 20))
    if intent.kind == "city":
        return int(getattr(settings, "RAG_TOPK_CITY_CANDIDATES", 20))
    if intent.attribute in ("status", "job", "seniority"):
        return int(getattr(settings, "RAG_TOPK_ATTRIBUTE_CANDIDATES", 20))
    return int(getattr(settings, "RAG_MAX_CONTACTS_CANDIDATES", 20))


def _intent_response_top_k(intent: RAGIntent) -> int:
    if intent.prefer_list or intent.kind == "list_all":
        return int(getattr(settings, "RAG_TOPK_LIST_RESPONSE", 15))
    return int(getattr(settings, "RAG_TOPK_ENTITY_RESPONSE", 10))


def _qs_ordered_by_ids(base: QuerySet, ids: list[int], kw_limit: int) -> QuerySet:
    if not ids:
        return base.none()
    ids = ids[:kw_limit]
    order_expr = Case(
        *[When(pk=pk, then=Value(i)) for i, pk in enumerate(ids)],
        output_field=IntegerField(),
    )
    return base.filter(pk__in=ids).order_by(order_expr)


def _score_map_from_rank(ids: list[int], *, start: float = 1.0) -> dict[int, float]:
    out: dict[int, float] = {}
    for i, pk in enumerate(ids):
        out[pk] = start / (i + 1)
    return out


def _keyword_filter_q(keyword_terms: list[str]) -> Q:
    q = Q()
    for term in keyword_terms:
        q |= (
            Q(first_name__icontains=term)
            | Q(last_name__icontains=term)
            | Q(phone_number__icontains=term)
            | Q(city__icontains=term)
            | Q(job__icontains=term)
            | Q(seniority__icontains=term)
        )
    return q


def _job_constraint_q_from_norm(norm: str, contact_model) -> Q | None:
    norm_folded = _fold_for_alias_key(norm)
    matched_values: list[str] = []
    for value, _ in contact_model.Job.choices:
        folded = _fold_for_alias_key(value)
        if folded and folded in norm_folded and value not in matched_values:
            matched_values.append(value)
    if not matched_values:
        return None
    q = Q()
    for value in matched_values:
        q |= Q(job__iexact=value)
    return q


def _status_constraint_q_from_norm(norm: str) -> Q | None:
    requested = _requested_statuses(norm)
    if not requested:
        return None
    q = Q()
    for name in requested:
        q |= Q(status__name__iexact=name)
    return q


def _seniority_constraint_q_from_norm(norm: str) -> Q | None:
    requested = _requested_seniority(norm)
    if not requested:
        return None
    q = Q()
    for level in requested:
        q |= Q(seniority__iexact=level)
    return q


def _retrieve_unified_search_with_meta(
    base: QuerySet,
    user_message: str,
    constraint_q: Q | None,
    keyword_terms: list[str],
    *,
    kw_limit: int,
    force_use_hybrid: bool | None = None,
) -> tuple[QuerySet, dict[str, Any]]:
    msg = (user_message or "").strip()
    default_hybrid = (
        connection.vendor == "postgresql"
        and getattr(settings, "RAG_USE_HYBRID", True)
    )
    use_hybrid = (
        default_hybrid
        if force_use_hybrid is None
        else (default_hybrid and bool(force_use_hybrid))
    )
    meaningful_kw = filter_meaningful_keyword_terms(keyword_terms)
    hybrid_eligible = constraint_q is not None or bool(meaningful_kw)
    hids: list[int] = []
    if use_hybrid and msg and hybrid_eligible:
        from .hybrid import hybrid_contact_ids

        hids = hybrid_contact_ids(msg)
    meta: dict[str, Any] = {
        "source": "none",
        "hybrid_ids": hids[:kw_limit],
        "candidate_scores": _score_map_from_rank(hids[:kw_limit], start=1.0),
    }

    if constraint_q is not None:
        strict_base = base.filter(constraint_q).distinct()
        strict_with_keywords: list[int] = []
        if meaningful_kw:
            strict_with_keywords = list(
                strict_base.filter(_keyword_filter_q(meaningful_kw))
                .order_by("last_name", "first_name")
                .values_list("pk", flat=True)[: max(kw_limit * 3, 60)]
            )
        strict_list = strict_with_keywords or list(
            strict_base.order_by("last_name", "first_name").values_list(
                "pk", flat=True
            )[: max(kw_limit * 3, 60)]
        )
        meta["strict_ids"] = strict_list[:kw_limit]
        strict_set = set(strict_list)
        if not strict_set:
            return base.none(), {**meta, "source": "constraint_empty"}
        if not hids:
            qs = _qs_ordered_by_ids(base, strict_list, kw_limit)
            strict_rank = list(qs.values_list("pk", flat=True))
            return qs, {
                **meta,
                "source": (
                    "constraint_keyword_only"
                    if strict_with_keywords
                    else "constraint_only"
                ),
                "candidate_scores": _score_map_from_rank(strict_rank, start=0.9),
            }
        ordered: list[int] = []
        for pk in hids:
            if pk in strict_set and pk not in ordered:
                ordered.append(pk)
            if len(ordered) >= kw_limit:
                break
        for pk in strict_list:
            if len(ordered) >= kw_limit:
                break
            if pk not in ordered:
                ordered.append(pk)
        score_map = _score_map_from_rank(ordered, start=1.0)
        return _qs_ordered_by_ids(base, ordered, kw_limit), {
            **meta,
            "source": "constraint_then_hybrid",
            "candidate_scores": score_map,
        }

    if not keyword_terms:
        return base.none(), {**meta, "source": "no_terms"}
    if hids:
        return _qs_ordered_by_ids(base, hids, kw_limit), {**meta, "source": "hybrid"}
    q = _keyword_filter_q(keyword_terms)
    qs = base.filter(q).distinct().order_by("last_name", "first_name")[:kw_limit]
    ids = list(qs.values_list("pk", flat=True))
    return qs, {
        **meta,
        "source": "keyword",
        "candidate_scores": _score_map_from_rank(ids, start=0.8),
    }


def _contact_text_tokens(c) -> set[str]:
    status_name = (getattr(c, "status", None).name if getattr(c, "status", None) else "")
    blob = " ".join(
        [
            c.first_name or "",
            c.last_name or "",
            c.phone_number or "",
            c.city or "",
            c.job or "",
            c.seniority or "",
            status_name or "",
        ]
    ).lower()
    return set(re.findall(r"[a-z0-9+]{2,}", blob))


def _similarity_for_diversity(a, b) -> float:
    if (a.first_name, a.last_name) == (b.first_name, b.last_name):
        return 1.0
    score = 0.0
    if (a.city or "").strip().lower() == (b.city or "").strip().lower():
        score += 0.25
    if (a.job or "").strip().lower() == (b.job or "").strip().lower():
        score += 0.2
    if (a.seniority or "").strip().lower() == (b.seniority or "").strip().lower():
        score += 0.15
    return min(score, 0.7)


def _rerank_contact_rows(
    rows: list,
    *,
    intent: RAGIntent,
    user_message: str,
    candidate_scores: dict[int, float],
    top_n: int,
) -> tuple[list, list[dict[str, float | int]]]:
    norm = preprocess_message(user_message or "")
    message_terms = set(filter_meaningful_keyword_terms(_keyword_terms(norm, user_message or "")))
    requested_digits = _digits_only(user_message or "")
    requested_statuses = _requested_statuses(norm)
    requested_seniority = _requested_seniority(norm)
    scored: list[tuple[Any, float]] = []
    for c in rows:
        tokens = _contact_text_tokens(c)
        overlap = len(tokens & message_terms)
        score = 0.0
        score += candidate_scores.get(int(c.pk), 0.0) * 1.4
        score += overlap * 0.5
        if intent.kind == "phone" and intent.phone_digits and intent.phone_digits in (c.phone_number or ""):
            score += 4.0
        if requested_digits and requested_digits in _digits_only(c.phone_number or ""):
            score += 2.5
        full_name = f"{c.first_name} {c.last_name}".lower()
        if full_name in (user_message or "").lower():
            score += 3.0
        if intent.kind == "city" and intent.city_terms:
            city_fold = _fold_for_alias_key(c.city or "")
            if any(_fold_for_alias_key(term) in city_fold for term in intent.city_terms):
                score += 1.6
            else:
                score -= 2.0
        if intent.attribute == "status" and "status" in tokens:
            score += 0.8
        if intent.attribute == "status" and requested_statuses:
            if (c.status.name or "").lower() in requested_statuses:
                score += 1.6
            else:
                score -= 2.4
        if intent.attribute == "job" and (c.job or "").lower() in (user_message or "").lower():
            score += 1.2
        if intent.attribute == "job" and message_terms:
            job_tokens = set(re.findall(r"[a-z]{2,}", (c.job or "").lower()))
            if job_tokens and not (job_tokens & message_terms):
                score -= 1.2
        if intent.attribute == "seniority" and (c.seniority or "").lower() in (user_message or "").lower():
            score += 1.2
        if intent.attribute == "seniority" and requested_seniority:
            if (c.seniority or "").lower() in requested_seniority:
                score += 1.8
            else:
                score -= 2.6
        scored.append((c, score))

    scored.sort(
        key=lambda item: (
            -item[1],
            (item[0].last_name or "").lower(),
            (item[0].first_name or "").lower(),
        )
    )
    telemetry_scores = [
        {"id": int(c.pk), "score": round(score, 4)} for c, score in scored[:20]
    ]
    if not intent.prefer_list:
        return [c for c, _ in scored[:top_n]], telemetry_scores

    selected: list[tuple[Any, float]] = []
    pool = scored[: max(top_n * 4, 12)]
    while pool and len(selected) < top_n:
        best_idx = 0
        best_score = -10_000.0
        for idx, (cand, base_score) in enumerate(pool):
            if not selected:
                mmr = base_score
            else:
                sim = max(_similarity_for_diversity(cand, pick[0]) for pick in selected)
                mmr = 0.75 * base_score - 0.25 * sim
            if mmr > best_score:
                best_score = mmr
                best_idx = idx
        selected.append(pool.pop(best_idx))
    return [c for c, _ in selected], telemetry_scores


def _should_use_hybrid_for_intent(
    *,
    intent: RAGIntent,
    base: QuerySet,
    constraint_q: Q | None,
    state_locked_entity: bool = False,
) -> bool | None:
    if state_locked_entity:
        return False
    if intent.kind == "phone":
        return False
    if intent.kind == "keyword" and not intent.prefer_list and intent.attribute is None:
        # Entity-exact style questions are usually best with strict lexical match.
        return False
    if constraint_q is None:
        return True if intent.prefer_list else None
    strict_count = base.filter(constraint_q).distinct().count()
    threshold = int(getattr(settings, "RAG_HYBRID_ENABLE_BELOW_STRICT_COUNT", 3))
    return strict_count < max(1, threshold)


def retrieve_contacts_queryset(user_message: str) -> tuple[QuerySet, RAGIntent]:
    qs, intent, _ = retrieve_contacts_queryset_with_meta(user_message)
    return qs, intent


def retrieve_contacts_queryset_with_meta(
    user_message: str,
    *,
    state_locked_entity: bool = False,
) -> tuple[QuerySet, RAGIntent, dict[str, Any]]:
    from ..models import Contact

    canonical = canonicalize_query(user_message or "")
    base = Contact.objects.select_related("status")
    norm = canonical.normalized
    intent = detect_intent(norm, canonical.original or "")
    candidate_limit = max(20, _intent_candidate_top_k(intent))
    response_limit = _intent_response_top_k(intent)
    if not canonical.is_english:
        return base.none(), intent, {"source": "non_english_query"}

    if intent.kind == "list_all":
        intent.list_total = Contact.objects.count()
        return (
            base.none(),
            intent,
            {"source": "list_all", "candidate_ids": [], "final_ranked": []},
        )

    if intent.kind == "phone" and intent.phone_digits:
        qs = (
            base.filter(phone_number__icontains=intent.phone_digits)
            .distinct()
            .order_by("last_name", "first_name")[:candidate_limit]
        )
        rows = list(qs)
        reranked_rows, score_rows = _rerank_contact_rows(
            rows,
            intent=intent,
            user_message=user_message or "",
            candidate_scores={},
            top_n=response_limit,
        )
        ids = [int(c.pk) for c in reranked_rows]
        return (
            _qs_ordered_by_ids(base, ids, response_limit),
            intent,
            {
                "source": "phone_direct",
                "candidate_ids": [int(c.pk) for c in rows],
                "final_ranked": score_rows[:response_limit],
            },
        )

    attr_q = _attribute_constraint_q(intent, norm, Contact)

    constraint_q: Q | None = None

    if intent.kind == "city" and intent.city_terms:
        city_constraint_q = _build_city_constraint_q(list(intent.city_terms))
        if city_constraint_q is None:
            return base.none(), intent, {"source": "city_no_constraint"}
        constraint_q = city_constraint_q

    if constraint_q is None:
        mono = norm.strip()
        if mono and " " not in mono:
            mono_src = _normalize_city_fragment(mono)
            key = _fold_for_alias_key(mono_src)
            if key not in _CITY_ALIASES:
                key = _fold_for_alias_key(mono)
            if key in _CITY_ALIASES:
                expanded = list(dict.fromkeys(_expand_city_terms(mono_src)))
                constraint_q = _build_city_constraint_q(expanded)
    if attr_q is not None:
        constraint_q = attr_q if constraint_q is None else (constraint_q & attr_q)

    # Apply additional attribute constraints detected in the query, even when
    # intent.attribute points only to one axis (e.g. "backend developer junior").
    extra_job_q = _job_constraint_q_from_norm(norm, Contact)
    extra_status_q = _status_constraint_q_from_norm(norm)
    extra_seniority_q = _seniority_constraint_q_from_norm(norm)
    if extra_job_q is not None and intent.attribute != "job":
        constraint_q = extra_job_q if constraint_q is None else (constraint_q & extra_job_q)
    if extra_status_q is not None and intent.attribute != "status":
        constraint_q = (
            extra_status_q if constraint_q is None else (constraint_q & extra_status_q)
        )
    if extra_seniority_q is not None and intent.attribute != "seniority":
        constraint_q = (
            extra_seniority_q
            if constraint_q is None
            else (constraint_q & extra_seniority_q)
        )
    terms = _keyword_terms(norm, canonical.original or "")
    meaningful = filter_meaningful_keyword_terms(terms)
    if constraint_q is None and not meaningful:
        return base.none(), intent, {"source": "no_meaningful_terms"}

    force_use_hybrid = _should_use_hybrid_for_intent(
        intent=intent,
        base=base,
        constraint_q=constraint_q,
        state_locked_entity=state_locked_entity,
    )
    qs, retrieve_meta = _retrieve_unified_search_with_meta(
        base,
        canonical.normalized or "",
        constraint_q,
        meaningful,
        kw_limit=candidate_limit,
        force_use_hybrid=force_use_hybrid,
    )
    rows = list(qs)
    reranked_rows, score_rows = _rerank_contact_rows(
        rows,
        intent=intent,
        user_message=canonical.normalized or "",
        candidate_scores=retrieve_meta.get("candidate_scores") or {},
        top_n=response_limit,
    )
    ids = [int(c.pk) for c in reranked_rows]
    final_qs = _qs_ordered_by_ids(base, ids, response_limit)
    retrieve_meta["candidate_ids"] = [int(c.pk) for c in rows]
    retrieve_meta["final_ids"] = ids
    retrieve_meta["final_ranked"] = score_rows[:response_limit]
    retrieve_meta["force_use_hybrid"] = force_use_hybrid
    return final_qs, intent, retrieve_meta


def format_rag_block(user_message: str) -> str:
    qs, intent = retrieve_contacts_queryset(user_message)
    rows = list(qs)
    return _format_rag_block_from_rows(rows, intent)


def resolve_entity_aware_rag(
    user_message: str,
    dialogue_state: DialogueState | None = None,
) -> EntityAwareRAGResult:
    from ..models import Contact

    state = dialogue_state or DialogueState()
    base = Contact.objects.select_related("status")
    canonical = canonicalize_query(user_message or "")
    norm = canonical.normalized
    if not canonical.is_english:
        _debug_log_active_contact(
            "resolve_language_rejected",
            intent={"kind": "language_rejected", "strict_followup": False},
            state_before={
                "active_contact_id": state.active_contact_id,
                "active_contact_name": state.active_contact_name,
            },
            state_after={
                "active_contact_id": state.active_contact_id,
                "active_contact_name": state.active_contact_name,
            },
            retrieved_count=0,
        )
        return EntityAwareRAGResult(
            rag_block=None,
            dialogue_state=state,
            clarification=english_only_error_message(),
            telemetry={
                "intent": {"kind": "language_rejected", "strict_followup": False},
                "state_before": {
                    "active_contact_id": state.active_contact_id,
                    "active_contact_name": state.active_contact_name,
                },
                "state_after": {
                    "active_contact_id": state.active_contact_id,
                    "active_contact_name": state.active_contact_name,
                },
            },
        )
    attr = detect_attribute_question(norm)
    has_followup_pronoun = _has_followup_pronoun(norm)
    state_before = {
        "active_contact_id": state.active_contact_id,
        "active_contact_name": state.active_contact_name,
    }

    if has_followup_pronoun:
        if not state.active_contact_id:
            _debug_log_active_contact(
                "resolve_followup_no_active_contact",
                intent={"kind": "followup", "attribute": attr, "strict_followup": True},
                state_before=state_before,
                state_after={"active_contact_id": None, "active_contact_name": None},
                retrieved_count=0,
            )
            return EntityAwareRAGResult(
                rag_block=None,
                dialogue_state=DialogueState(),
                clarification=(
                    "I cannot determine which contact you mean. "
                    "Please provide full name or phone number."
                ),
                telemetry={
                    "intent": {"kind": "followup", "attribute": attr, "strict_followup": True},
                    "state_before": state_before,
                    "state_after": {"active_contact_id": None, "active_contact_name": None},
                },
            )
        contact = base.filter(pk=state.active_contact_id).first()
        if not contact:
            _debug_log_active_contact(
                "resolve_followup_active_contact_missing",
                intent={"kind": "followup", "attribute": attr, "strict_followup": True},
                state_before=state_before,
                state_after={"active_contact_id": None, "active_contact_name": None},
                retrieved_count=0,
            )
            return EntityAwareRAGResult(
                rag_block=None,
                dialogue_state=DialogueState(),
                clarification=(
                    "The active contact is no longer available. "
                    "Please provide full name or phone number."
                ),
                telemetry={
                    "intent": {"kind": "followup", "attribute": attr, "strict_followup": True},
                    "state_before": state_before,
                    "state_after": {"active_contact_id": None, "active_contact_name": None},
                },
            )
        followup_intent = RAGIntent(
            kind="keyword",
            attribute=attr,
            prefer_list=False,
        )
        block = _format_rag_block_from_rows([contact], followup_intent)
        next_state = DialogueState(
            active_contact_id=contact.pk,
            active_contact_name=f"{contact.first_name} {contact.last_name}",
        )
        _debug_log_active_contact(
            "resolve_followup_resolved_from_active_contact",
            intent={"kind": "followup", "attribute": attr, "strict_followup": True},
            state_before=state_before,
            state_after={
                "active_contact_id": next_state.active_contact_id,
                "active_contact_name": next_state.active_contact_name,
            },
            retrieved_count=1,
        )
        return EntityAwareRAGResult(
            rag_block=block,
            dialogue_state=next_state,
            answer_mode="entity",
            telemetry={
                "intent": {
                    "kind": "followup",
                    "attribute": attr,
                    "strict_followup": True,
                },
                "retrieved_count": 1,
                "top_ids_and_scores": [{"id": int(contact.pk), "score": 1.0}],
                "state_before": state_before,
                "state_after": {
                    "active_contact_id": next_state.active_contact_id,
                    "active_contact_name": next_state.active_contact_name,
                },
            },
        )

    qs, intent, retrieve_meta = retrieve_contacts_queryset_with_meta(user_message)
    rows = list(qs)
    explicit = _explicit_contact_from_message(base, user_message)
    answer_mode: Literal["entity", "list"] = "list" if intent.prefer_list else "entity"
    rag_rows = rows
    if explicit is not None and intent.kind != "list_all":
        new_state = DialogueState(
            active_contact_id=explicit.pk,
            active_contact_name=f"{explicit.first_name} {explicit.last_name}",
        )
    elif len(rows) == 1 and intent.kind != "list_all":
        c = rows[0]
        new_state = DialogueState(
            active_contact_id=c.pk,
            active_contact_name=f"{c.first_name} {c.last_name}",
        )
    elif rows and answer_mode == "entity" and intent.kind != "list_all":
        # In entity mode the assistant should pick one best contact.
        # Persist top-ranked entity so pronoun follow-ups can resolve correctly.
        c = rows[0]
        new_state = DialogueState(
            active_contact_id=c.pk,
            active_contact_name=f"{c.first_name} {c.last_name}",
        )
    elif len(rows) > 1:
        # Keep previously selected entity on ambiguous retrieval.
        new_state = state
    elif intent.kind == "list_all":
        # Explicit list-all acts as a context reset.
        new_state = DialogueState()
    else:
        new_state = state

    telemetry = {
        "intent": {
            "kind": intent.kind,
            "attribute": intent.attribute,
            "prefer_list": intent.prefer_list,
        },
        "retrieved_count": len(rows),
        "snippet_count": len(rag_rows),
        "top_ids_and_scores": retrieve_meta.get("final_ranked", []),
        "candidate_source": retrieve_meta.get("source"),
        "force_use_hybrid": retrieve_meta.get("force_use_hybrid"),
        "candidate_ids": retrieve_meta.get("candidate_ids", []),
        "state_before": state_before,
        "state_after": {
            "active_contact_id": new_state.active_contact_id,
            "active_contact_name": new_state.active_contact_name,
        },
    }
    logger.debug("rag_resolver_telemetry=%s", telemetry)
    _debug_log_active_contact(
        "resolve_retrieval_completed",
        intent=telemetry.get("intent"),
        state_before=telemetry.get("state_before"),
        state_after=telemetry.get("state_after"),
        retrieved_count=telemetry.get("retrieved_count"),
    )
    return EntityAwareRAGResult(
        rag_block=_format_rag_block_from_rows(rag_rows, intent),
        dialogue_state=new_state,
        answer_mode=answer_mode,
        telemetry=telemetry,
    )
