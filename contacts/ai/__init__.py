"""
Chat assistant and RAG for contacts (prompts, retrieval, OpenAI).
"""

from .chat_service import get_ai_reply
from .prompts import CHAT_SYSTEM_PERSONA, CHAT_SYSTEM_RAG_RULES, chat_system_messages
from .rag import (
    RAGIntent,
    build_user_content_with_rag,
    detect_intent,
    format_rag_block,
    preprocess_message,
    retrieve_contacts_queryset,
    translit_cyrillic_to_latin,
)

__all__ = (
    "CHAT_SYSTEM_PERSONA",
    "CHAT_SYSTEM_RAG_RULES",
    "RAGIntent",
    "build_user_content_with_rag",
    "chat_system_messages",
    "detect_intent",
    "format_rag_block",
    "get_ai_reply",
    "preprocess_message",
    "retrieve_contacts_queryset",
    "translit_cyrillic_to_latin",
)
