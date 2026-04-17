import json
import logging
import os
import redis
from django.conf import settings
from openai import OpenAI

from .prompts import (
    CHAT_HISTORY_SUMMARY_MARKER,
    CHAT_ROLLING_SUMMARY_SYSTEM,
    CHAT_SYSTEM_PERSONA,
    CHAT_SYSTEM_RAG_RULES,
    chat_system_messages,
)
from .query_canonicalizer import canonicalize_query, english_only_error_message
from .rag import (
    DialogueState,
    build_user_content_with_rag,
    build_user_content_without_rag,
    compose_user_payload_parts,
    resolve_entity_aware_rag,
)
from .rag_gate import should_skip_rag_entirely
from .token_estimate import estimate_tokens_chat
from .usage import record_openai_usage

logger = logging.getLogger(__name__)

_openai_client: OpenAI | None = None
_redis_client: redis.Redis | None = None


def _get_openai_client() -> OpenAI:
    global _openai_client
    if _openai_client is None:
        api_key = os.getenv("OPENAI_API_KEY")
        if not api_key:
            raise ValueError("OPENAI_API_KEY is missing in .env")
        _openai_client = OpenAI(api_key=api_key)
    return _openai_client


def _get_redis():
    global _redis_client
    if _redis_client is None:
        _redis_client = redis.from_url(settings.REDIS_URL, decode_responses=True)
    return _redis_client


def _reset_redis_client():
    global _redis_client
    _redis_client = None


def _chat_key(chat_id: str) -> str:
    return f"{settings.CHAT_REDIS_KEY_PREFIX}{chat_id}"


def _load_chat_history(chat_id: str) -> list:
    try:
        raw = _get_redis().get(_chat_key(chat_id))
    except redis.RedisError as e:
        logger.warning("Redis unavailable, chat history was not loaded: %s", e)
        _reset_redis_client()
        return []
    if not raw:
        return []
    try:
        data = json.loads(raw)
        if isinstance(data, list):
            return data
    except json.JSONDecodeError:
        pass
    return []


def get_chat_messages_for_client(chat_id: str) -> list[dict]:
    return list(_trim_history(_load_chat_history(chat_id)))


def delete_chat_history(chat_id: str) -> None:
    if not chat_id:
        return
    try:
        _get_redis().delete(_chat_key(chat_id))
    except redis.RedisError as e:
        logger.warning("Redis unavailable, chat history was not deleted: %s", e)
        _reset_redis_client()


def _save_chat_history(chat_id: str, messages: list) -> None:
    try:
        r = _get_redis()
        r.setex(
            _chat_key(chat_id),
            settings.CHAT_HISTORY_TTL,
            json.dumps(messages, ensure_ascii=False),
        )
    except redis.RedisError as e:
        logger.warning("Redis unavailable, chat history was not saved: %s", e)
        _reset_redis_client()


def _trim_history(messages: list) -> list:
    max_items = settings.CHAT_HISTORY_MAX_MESSAGES
    if len(messages) <= max_items:
        return messages
    return messages[-max_items:]


def _chat_model() -> str:
    return getattr(settings, "OPENAI_CHAT_MODEL", "gpt-5-nano")


def _truncate_for_history(text: str, max_chars: int) -> str:
    if not text or len(text) <= max_chars:
        return text
    cut = max_chars - 60
    return text[:cut].rstrip() + "\n... [answer truncated for chat history]"


def _trim_assistant_turns_for_history(messages: list) -> list:
    mx = int(getattr(settings, "CHAT_ASSISTANT_HISTORY_MAX_CHARS", 1200))
    out = []
    for m in messages:
        if m.get("role") == "assistant" and isinstance(m.get("content"), str):
            out.append({**m, "content": _truncate_for_history(m["content"], mx)})
        else:
            out.append(m)
    return out


def _transcript_from_messages(msgs: list) -> str:
    parts: list[str] = []
    for m in msgs:
        r = (m.get("role") or "").strip().lower()
        c = (m.get("content") or "").strip()
        if not c:
            continue
        parts.append(f"{r.upper()}: {c}")
    return "\n\n".join(parts)


def _clip_for_summary(text: str, max_chars: int) -> str:
    t = (text or "").strip()
    if len(t) <= max_chars:
        return t
    cut = max_chars - 120
    return t[:cut].rstrip() + "\n\n[Fragment truncated for summary length.]"


def _summarize_transcript(transcript: str) -> str:
    t = (transcript or "").strip()
    if not t:
        return ""
    model = getattr(settings, "CHAT_SUMMARY_MODEL", None) or _chat_model()
    user_block = (
        "Compress the following dialogue fragment (USER/ASSISTANT labels preserved):\n\n" + t
    )
    messages = [
        {"role": "system", "content": CHAT_ROLLING_SUMMARY_SYSTEM},
        {"role": "user", "content": user_block},
    ]
    client = _get_openai_client()
    max_ct = int(getattr(settings, "CHAT_ROLLING_SUMMARY_MAX_COMPLETION", 500))
    try:
        response = client.chat.completions.create(
            model=model,
            messages=messages,
            max_completion_tokens=max_ct,
        )
    except Exception as exc:
        logger.warning("Rolling summary OpenAI call failed: %s", exc)
        return ""
    est_in = estimate_tokens_chat(CHAT_ROLLING_SUMMARY_SYSTEM + user_block, model)
    record_openai_usage(
        operation="chat",
        model=model,
        usage=getattr(response, "usage", None),
        est_tokens_user_message=est_in,
    )
    raw = (response.choices[0].message.content or "").strip()
    return raw or ""


def _apply_rolling_summary(messages: list) -> list:
    if not getattr(settings, "CHAT_ROLLING_SUMMARY_ENABLED", True):
        return messages
    trigger = int(getattr(settings, "CHAT_ROLLING_SUMMARY_TRIGGER_MESSAGES", 16))
    trigger = max(trigger, 4)
    keep = int(getattr(settings, "CHAT_ROLLING_SUMMARY_KEEP_MESSAGES", 8))
    keep = max(2, (keep // 2) * 2)
    max_keep = max(2, ((trigger - 2) // 2) * 2)
    keep = min(keep, max_keep)
    if len(messages) <= trigger:
        return messages
    if len(messages) <= keep + 1:
        return messages
    prefix = messages[:-keep]
    if len(prefix) < 2:
        return messages
    max_in = int(getattr(settings, "CHAT_ROLLING_SUMMARY_MAX_INPUT_CHARS", 14000))
    transcript = _clip_for_summary(_transcript_from_messages(prefix), max_in)
    summary = _summarize_transcript(transcript)
    if not summary.strip():
        return messages
    head_user = {
        "role": "user",
        "content": f"{CHAT_HISTORY_SUMMARY_MARKER}\n\n{summary.strip()}",
    }
    bridge = {"role": "assistant", "content": "Understood, let's continue."}
    return [head_user, bridge] + messages[-keep:]


def _finalize_and_save_history(
    chat_id: str, history: list, user_message: str, assistant_text: str
) -> None:
    updated = history + [
        {"role": "user", "content": user_message},
        {"role": "assistant", "content": assistant_text},
    ]
    updated = _trim_assistant_turns_for_history(updated)
    updated = _trim_history(updated)
    updated = _apply_rolling_summary(updated)
    _save_chat_history(chat_id, updated)


def _chat_prompt_usage_extras(
    message: str,
    history: list,
    model: str,
    *,
    no_rag: bool = False,
    rag_block: str | None = None,
    answer_mode: str | None = None,
) -> dict:
    sys1 = estimate_tokens_chat(CHAT_SYSTEM_PERSONA, model)
    sys2 = estimate_tokens_chat(CHAT_SYSTEM_RAG_RULES, model)
    hist = 0
    for m in history or []:
        c = m.get("content") or ""
        if c:
            hist += estimate_tokens_chat(c, model)
    u = message or ""
    if no_rag:
        full = build_user_content_without_rag(message)
        return {
            "est_tokens_system_persona": sys1,
            "est_tokens_system_rag_rules": sys2,
            "est_tokens_history": hist,
            "est_tokens_rag_context": 0,
            "est_tokens_user_envelope": max(
                0, estimate_tokens_chat(full, model) - estimate_tokens_chat(u, model)
            ),
            "est_tokens_user_message": estimate_tokens_chat(u, model),
        }
    prefix, block, suffix, u = compose_user_payload_parts(
        message,
        rag_block=rag_block,
        answer_mode=answer_mode,  # type: ignore[arg-type]
    )
    env_tokens = estimate_tokens_chat(prefix + suffix, model)
    rag_tokens = estimate_tokens_chat(block, model)
    user_tokens = estimate_tokens_chat(u, model)
    return {
        "est_tokens_system_persona": sys1,
        "est_tokens_system_rag_rules": sys2,
        "est_tokens_history": hist,
        "est_tokens_rag_context": rag_tokens,
        "est_tokens_user_envelope": env_tokens,
        "est_tokens_user_message": user_tokens,
    }


def _log_chat_telemetry(
    *,
    message: str,
    rag_telemetry: dict | None,
    skip_rag: bool,
    answer_text: str,
    answer_mode: str | None,
) -> None:
    payload = {
        "event": "chat_query_telemetry",
        "query": message,
        "skip_rag": skip_rag,
        "detected_intent": (rag_telemetry or {}).get("intent"),
        "retrieved_count": (rag_telemetry or {}).get("retrieved_count", 0),
        "top_ids_and_scores": (rag_telemetry or {}).get("top_ids_and_scores", []),
        "state_transitions": {
            "before": (rag_telemetry or {}).get("state_before"),
            "after": (rag_telemetry or {}).get("state_after"),
        },
        "answer": {
            "length": len((answer_text or "").strip()),
            "type": answer_mode or "no_rag",
        },
    }
    logger.info("chat_telemetry=%s", json.dumps(payload, ensure_ascii=False))


def _stream_openai(messages: list, *, usage_extras: dict | None = None):
    client = _get_openai_client()
    model = _chat_model()
    create_kwargs = dict(
        model=model,
        messages=messages,
        max_completion_tokens=2048,
        stream=True,
    )
    try:
        response_stream = client.chat.completions.create(
            **create_kwargs,
            stream_options={"include_usage": True},
        )
    except TypeError:
        response_stream = client.chat.completions.create(**create_kwargs)
    usage_recorded = False
    for chunk in response_stream:
        usage = getattr(chunk, "usage", None)
        if usage is not None and not usage_recorded:
            record_openai_usage(
                operation="chat_stream",
                model=model,
                usage=usage,
                **(usage_extras or {}),
            )
            usage_recorded = True
        if not chunk.choices:
            continue
        content = chunk.choices[0].delta.content
        if content:
            yield content


def _complete_openai(messages: list, *, usage_extras: dict | None = None) -> str:
    client = _get_openai_client()
    model = _chat_model()
    response = client.chat.completions.create(
        model=model,
        messages=messages,
        max_completion_tokens=2048,
    )
    record_openai_usage(
        operation="chat",
        model=model,
        usage=getattr(response, "usage", None),
        **(usage_extras or {}),
    )
    text = response.choices[0].message.content
    return (text or "").strip() or "The model returned an empty response."


def get_ai_reply(
    message: str,
    stream: bool = False,
    chat_id: str | None = None,
    *,
    dialogue_state: DialogueState | None = None,
):
    canonical = canonicalize_query(message or "")
    if not canonical.is_english:
        fallback = english_only_error_message()
        return fallback, dialogue_state or DialogueState()

    message = canonical.normalized or (message or "")
    state = dialogue_state or DialogueState()
    skip_rag = should_skip_rag_entirely(message)
    entity = None
    rag_block: str | None = None
    answer_mode: str | None = None
    if not skip_rag:
        entity = resolve_entity_aware_rag(message, state)
        state = entity.dialogue_state
        answer_mode = entity.answer_mode
        if entity.clarification:
            if stream:
                def clarification_stream():
                    yield entity.clarification
                    _log_chat_telemetry(
                        message=message,
                        rag_telemetry=entity.telemetry,
                        skip_rag=skip_rag,
                        answer_text=entity.clarification,
                        answer_mode=entity.answer_mode,
                    )
                    if chat_id:
                        history = _trim_history(_load_chat_history(chat_id))
                        _finalize_and_save_history(chat_id, history, message, entity.clarification)

                return clarification_stream(), state
            if chat_id:
                history = _trim_history(_load_chat_history(chat_id))
                _finalize_and_save_history(chat_id, history, message, entity.clarification)
            _log_chat_telemetry(
                message=message,
                rag_telemetry=entity.telemetry,
                skip_rag=skip_rag,
                answer_text=entity.clarification,
                answer_mode=entity.answer_mode,
            )
            return entity.clarification, state
        rag_block = entity.rag_block

    user_payload = (
        build_user_content_without_rag(message)
        if skip_rag
        else build_user_content_with_rag(
            message,
            rag_block=rag_block,
            answer_mode=answer_mode,
        )
    )
    system_msgs = chat_system_messages()
    if chat_id:
        history = _trim_history(_load_chat_history(chat_id))
        messages = system_msgs + history + [{"role": "user", "content": user_payload}]
    else:
        history = []
        messages = system_msgs + [{"role": "user", "content": user_payload}]

    model = _chat_model()
    usage_extras = _chat_prompt_usage_extras(
        message,
        history,
        model,
        no_rag=skip_rag,
        rag_block=rag_block,
        answer_mode=answer_mode,
    )

    if stream:
        if chat_id:

            def gen():
                parts = []
                for chunk in _stream_openai(messages, usage_extras=usage_extras):
                    parts.append(chunk)
                    yield chunk
                assistant = "".join(parts)
                _log_chat_telemetry(
                    message=message,
                    rag_telemetry=entity.telemetry if entity else None,
                    skip_rag=skip_rag,
                    answer_text=assistant,
                    answer_mode=answer_mode,
                )
                _finalize_and_save_history(chat_id, history, message, assistant)

            return gen(), state

        def gen_no_history():
            parts = []
            for chunk in _stream_openai(messages, usage_extras=usage_extras):
                parts.append(chunk)
                yield chunk
            _log_chat_telemetry(
                message=message,
                rag_telemetry=entity.telemetry if entity else None,
                skip_rag=skip_rag,
                answer_text="".join(parts),
                answer_mode=answer_mode,
            )

        return gen_no_history(), state

    text = _complete_openai(messages, usage_extras=usage_extras)
    _log_chat_telemetry(
        message=message,
        rag_telemetry=entity.telemetry if entity else None,
        skip_rag=skip_rag,
        answer_text=text,
        answer_mode=answer_mode,
    )
    if chat_id:
        _finalize_and_save_history(chat_id, history, message, text)
    return text, state
