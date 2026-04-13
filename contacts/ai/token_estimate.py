from __future__ import annotations
import functools
import logging

logger = logging.getLogger(__name__)


@functools.lru_cache(maxsize=32)
def _encoding_for_chat_model(model: str):
    import tiktoken

    key = (model or "").strip().lower()
    try:
        return tiktoken.encoding_for_model(model)
    except KeyError:
        pass
    if "gpt-4o" in key or "o4" in key or "gpt-5" in key or "nano" in key:
        try:
            return tiktoken.get_encoding("o200k_base")
        except KeyError:
            pass
    try:
        return tiktoken.get_encoding("cl100k_base")
    except Exception as exc:
        logger.warning("tiktoken fallback failed: %s", exc)
        raise


@functools.lru_cache(maxsize=8)
def _encoding_for_embedding_model(model: str):
    import tiktoken

    try:
        return tiktoken.encoding_for_model(model)
    except KeyError:
        return tiktoken.get_encoding("cl100k_base")


def estimate_tokens_chat(text: str, model: str) -> int:
    if not text:
        return 0
    enc = _encoding_for_chat_model(model)
    return len(enc.encode(text))


def estimate_tokens_embedding(text: str, model: str) -> int:
    if not text:
        return 0
    enc = _encoding_for_embedding_model(model)
    return len(enc.encode(text))
