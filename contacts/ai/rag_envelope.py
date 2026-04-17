from __future__ import annotations

from typing import Literal

from .retrieval import format_rag_block

USER_RAG_ENVELOPE_PREFIX = (
    "Contact database snippet (only these records are authoritative):\n"
)
USER_RAG_ENVELOPE_SUFFIX_LIST = (
    "\n\n"
    "List mode: if several contacts match, return a strict numbered list (1., 2., 3. ...).\n"
    "For each contact, use two lines: line one is name, line two is phone/city/job/seniority/status.\n"
    "Keep an empty line between contacts.\n\n"
    "User question: "
)
USER_RAG_ENVELOPE_SUFFIX_ENTITY = (
    "\n\n"
    "Entity mode: pick one most relevant contact from the snippet and answer only about that contact.\n"
    "If data is insufficient, ask for clarification and do not switch to other contacts.\n\n"
    "User question: "
)


def compose_user_payload_parts(
    user_message: str,
    *,
    rag_block: str | None = None,
    answer_mode: Literal["entity", "list"] | None = None,
) -> tuple[str, str, str, str]:
    block = rag_block if rag_block is not None else format_rag_block(user_message)
    u = user_message or ""
    mode = answer_mode
    if mode is None:
        mode = "list" if "ANSWER_MODE: list" in block else "entity"
    suffix = (
        USER_RAG_ENVELOPE_SUFFIX_LIST
        if mode == "list"
        else USER_RAG_ENVELOPE_SUFFIX_ENTITY
    )
    return (USER_RAG_ENVELOPE_PREFIX, block, suffix, u)


def build_user_content_with_rag(
    user_message: str,
    *,
    rag_block: str | None = None,
    answer_mode: Literal["entity", "list"] | None = None,
) -> str:
    prefix, block, suffix, u = compose_user_payload_parts(
        user_message,
        rag_block=rag_block,
        answer_mode=answer_mode,
    )
    return prefix + block + suffix + u


def build_user_content_without_rag(user_message: str) -> str:
    u = user_message or ""
    return (
        "The message does not look like a contact search request (too short or too generic).\n"
        "CRM context is not included. Do not invent records; reply briefly based on general meaning.\n\n"
        f"User question: {u}"
    )
