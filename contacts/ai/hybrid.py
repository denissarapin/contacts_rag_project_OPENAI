from __future__ import annotations

import logging
from typing import Sequence

from django.conf import settings
from django.db import connection

from .embeddings import embed_query_text

logger = logging.getLogger(__name__)


def _fts_query_text(text: str) -> str:
    t = (text or "").strip()
    if len(t) > 2000:
        t = t[:2000]
    return t


def fts_ranked_ids(query: str, limit: int) -> list[int]:
    q = _fts_query_text(query)
    if not q or connection.vendor != "postgresql":
        return []
    with connection.cursor() as cur:
        cur.execute(
            """
            SELECT id
            FROM contacts_contact
            WHERE search_vector @@ plainto_tsquery('simple', %s)
            ORDER BY ts_rank_cd(search_vector, plainto_tsquery('simple', %s)) DESC
            LIMIT %s
            """,
            [q, q, limit],
        )
        return [row[0] for row in cur.fetchall()]


def _vector_literal(vec: Sequence[float]) -> str:
    return "[" + ",".join(str(float(x)) for x in vec) + "]"


def vector_ranked_ids(query_embedding: Sequence[float], limit: int) -> list[int]:
    if (
        not query_embedding
        or connection.vendor != "postgresql"
        or limit <= 0
    ):
        return []
    expected_dim = int(getattr(settings, "RAG_EMBEDDING_DIMENSIONS", 1536))
    if len(query_embedding) != expected_dim:
        logger.warning(
            "Query embedding dim %d != expected %d; skipping vector search",
            len(query_embedding), expected_dim,
        )
        return []
    lit = _vector_literal(query_embedding)
    try:
        with connection.cursor() as cur:
            cur.execute(
                """
                SELECT id
                FROM contacts_contact
                WHERE embedding IS NOT NULL
                ORDER BY embedding <=> %s::vector
                LIMIT %s
                """,
                [lit, limit],
            )
            return [row[0] for row in cur.fetchall()]
    except Exception as exc:
        logger.warning("vector_ranked_ids failed (dimension mismatch?): %s", exc)
        return []


def rrf_merge_ranked_lists(lists: list[list[int]], k: int) -> list[int]:
    scores: dict[int, float] = {}
    for ranked in lists:
        for rank, cid in enumerate(ranked, start=1):
            scores[cid] = scores.get(cid, 0.0) + 1.0 / (k + rank)
    return sorted(scores.keys(), key=lambda i: scores[i], reverse=True)


def hybrid_contact_ids(user_message: str) -> list[int]:
    if connection.vendor != "postgresql":
        return []

    fts_top = getattr(settings, "RAG_HYBRID_FTS_TOP", 40)
    vec_top = getattr(settings, "RAG_HYBRID_VECTOR_TOP", 40)
    out_limit = getattr(settings, "RAG_MAX_CONTACTS", 20)
    rrf_k = getattr(settings, "RAG_RRF_K", 60)

    fts_ids = fts_ranked_ids(user_message, fts_top)
    emb = embed_query_text(user_message)
    vec_ids = vector_ranked_ids(emb, vec_top) if emb else []

    if not fts_ids and not vec_ids:
        return []

    merged = rrf_merge_ranked_lists([fts_ids, vec_ids], rrf_k)
    return merged[:out_limit]
