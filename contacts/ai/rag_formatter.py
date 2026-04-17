from __future__ import annotations

from django.conf import settings

from .rag_types import RAGIntent
from .token_estimate import estimate_tokens_chat


def _apply_rag_token_budget(text: str) -> str:
    budget = int(getattr(settings, "RAG_PROMPT_TOKEN_BUDGET", 0) or 0)
    t = (text or "").strip()
    if budget <= 0 or not t:
        return text or ""
    model = getattr(settings, "OPENAI_CHAT_MODEL", "gpt-4")
    note = "\n\n[Snippet truncated: not all records fit the RAG token budget.]"
    before_tokens = estimate_tokens_chat(t, model)
    if before_tokens <= budget:
        return text
    lines = t.split("\n")
    while len(lines) > 2 and estimate_tokens_chat("\n".join(lines) + note, model) > budget:
        lines.pop()
    return "\n".join(lines).rstrip() + note


def _format_rag_block_from_rows(rows: list, intent: RAGIntent) -> str:
    page_size = settings.RAG_LIST_PAGE_SIZE
    if intent.kind == "list_all" and intent.list_total is not None:
        body = (
            f"Total contacts in CRM: {intent.list_total}.\n"
            f"Requested list page: {intent.list_page} (page size {page_size}).\n"
            "Use the contacts page for the complete interactive list.\n"
            "Do not invent records that are not present in the snippet."
        )
        return _apply_rag_token_budget(body)

    if not rows:
        return _apply_rag_token_budget(
            "No matching contacts were found for this query. "
            "Do not invent any contact data."
        )

    compact = intent.kind in ("phone", "city") or intent.attribute in (
        "status",
        "job",
        "seniority",
    )
    answer_mode = "list" if intent.prefer_list else "entity"
    lines = [
        f"ANSWER_MODE: {answer_mode}",
        (
            "Format: return best contacts."
            if answer_mode == "list"
            else "Format: show all contacts and answer about them."
        ),
        f"Records in snippet: {len(rows)}.",
        "",
    ]
    include_phone = not compact or intent.attribute == "phone"
    for i, c in enumerate(rows, 1):
        if compact:
            parts = f"{i}. {c.first_name} {c.last_name}"
            if include_phone:
                parts += f" | phone={c.phone_number}"
            parts += f" | city={c.city} | status={c.status.name} | job={c.job} | seniority={c.seniority}"
            lines.append(parts)
        else:
            lines.append(f"{i}. **{c.first_name} {c.last_name}**")
            lines.append(
                f"   phone: {c.phone_number}, city: {c.city}, job: {c.job}, seniority: {c.seniority}, status: {c.status.name}"
            )
        lines.append("")
    return _apply_rag_token_budget("\n".join(lines).rstrip())
