import logging
import os

from django.conf import settings
from openai import OpenAI

from .token_estimate import estimate_tokens_embedding
from .usage import record_openai_usage

logger = logging.getLogger(__name__)

_client: OpenAI | None = None


def _get_client() -> OpenAI:
    global _client
    if _client is None:
        key = os.getenv("OPENAI_API_KEY")
        if not key:
            raise ValueError("OPENAI_API_KEY not found in .env")
        _client = OpenAI(api_key=key)
    return _client


def embed_texts(
    texts: list[str],
    *,
    embedding_kind: str = "unknown",
) -> list[list[float]]:
    if not texts:
        return []
    model = getattr(settings, "OPENAI_EMBEDDING_MODEL", "text-embedding-3-small")
    est_in = sum(estimate_tokens_embedding(t, model) for t in texts if t)
    resp = _get_client().embeddings.create(model=model, input=texts)
    record_openai_usage(
        operation="embedding",
        model=model,
        usage=getattr(resp, "usage", None),
        embedding_kind=embedding_kind,
        est_tokens_embedding_input=est_in,
    )
    return [list(d.embedding) for d in resp.data]


def embed_query_text(text: str) -> list[float] | None:
    t = (text or "").strip()
    if not t:
        return None
    if len(t) > 8000:
        t = t[:8000]
    try:
        return embed_texts([t], embedding_kind="query")[0]
    except Exception as exc:
        logger.warning("Embedding query failed: %s", exc)
        return None
