"""
Backward-compatible re-export shim.

The RAG pipeline has been split into focused modules:
  - rag_types.py     -- dataclasses, type aliases, regex patterns, constants
  - intent.py        -- intent detection, attribute parsing, query helpers
  - retrieval.py     -- retrieval engine, reranking, hybrid orchestration
  - rag_formatter.py -- RAG block formatting and token budgeting
  - rag_envelope.py  -- user payload composition and envelope constants

All public symbols are re-exported here so existing ``from .rag import X``
and ``from contacts.ai.rag import X`` statements continue to work.
"""
from __future__ import annotations

from .rag_types import (  # noqa: F401
    AttributeKind,
    DialogueState,
    EntityAwareRAGResult,
    IntentKind,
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

from .intent import (  # noqa: F401
    _attribute_constraint_q,
    _build_city_constraint_q,
    _digits_only,
    _expand_city_terms,
    _explicit_contact_from_message,
    _fold_for_alias_key,
    _fold_match_key,
    _has_followup_pronoun,
    _is_list_like_query,
    _keyword_terms,
    _normalize_city_fragment,
    _parse_list_page,
    _requested_seniority,
    _requested_statuses,
    detect_attribute_question,
    detect_intent,
    preprocess_message,
    translit_cyrillic_to_latin,
)

from .retrieval import (  # noqa: F401
    _contact_text_tokens,
    _intent_candidate_top_k,
    _intent_response_top_k,
    _qs_ordered_by_ids,
    _rerank_contact_rows,
    _retrieve_unified_search_with_meta,
    _score_map_from_rank,
    _should_use_hybrid_for_intent,
    _similarity_for_diversity,
    format_rag_block,
    resolve_entity_aware_rag,
    retrieve_contacts_queryset,
    retrieve_contacts_queryset_with_meta,
)

from .rag_formatter import (  # noqa: F401
    _apply_rag_token_budget,
    _format_rag_block_from_rows,
)

from .rag_envelope import (  # noqa: F401
    USER_RAG_ENVELOPE_PREFIX,
    USER_RAG_ENVELOPE_SUFFIX_ENTITY,
    USER_RAG_ENVELOPE_SUFFIX_LIST,
    build_user_content_with_rag,
    build_user_content_without_rag,
    compose_user_payload_parts,
)
