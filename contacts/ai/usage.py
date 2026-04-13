from __future__ import annotations
import logging
from typing import Any

logger = logging.getLogger(__name__)


def _usage_to_ints(usage: Any) -> tuple[int, int, int]:
    pt = int(getattr(usage, "prompt_tokens", None) or 0)
    ct = int(getattr(usage, "completion_tokens", None) or 0)
    tt = getattr(usage, "total_tokens", None)
    if tt is not None:
        tt = int(tt)
    else:
        tt = pt + ct
    return pt, ct, tt


def record_openai_usage(
    *,
    operation: str,
    model: str,
    usage: Any | None,
    embedding_kind: str | None = None,
    est_tokens_embedding_input: int | None = None,
    est_tokens_system_persona: int | None = None,
    est_tokens_system_rag_rules: int | None = None,
    est_tokens_history: int | None = None,
    est_tokens_rag_context: int | None = None,
    est_tokens_user_envelope: int | None = None,
    est_tokens_user_message: int | None = None,
) -> None:
    if usage is None:
        return
    try:
        pt, ct, tt = _usage_to_ints(usage)
    except (TypeError, ValueError) as exc:
        logger.warning("OpenAI usage parse failed: %s", exc)
        return
    if pt == 0 and ct == 0 and tt == 0:
        return
    try:
        from django.apps import apps

        OpenAIUsageRecord = apps.get_model("contacts", "OpenAIUsageRecord")
        OpenAIUsageRecord.objects.create(
            operation=operation,
            model=(model or "")[:80],
            prompt_tokens=pt,
            completion_tokens=ct,
            total_tokens=tt,
            embedding_kind=embedding_kind,
            est_tokens_embedding_input=est_tokens_embedding_input,
            est_tokens_system_persona=est_tokens_system_persona,
            est_tokens_system_rag_rules=est_tokens_system_rag_rules,
            est_tokens_history=est_tokens_history,
            est_tokens_rag_context=est_tokens_rag_context,
            est_tokens_user_envelope=est_tokens_user_envelope,
            est_tokens_user_message=est_tokens_user_message,
        )
    except Exception as exc:
        logger.warning("OpenAI usage DB write failed: %s", exc)
