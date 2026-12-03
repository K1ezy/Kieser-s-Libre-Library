"""Lazy package exports for core.services (PEP 562) to keep app startup fast."""

import importlib

_EXPORTS = {
    "IngestionService": ("core.services.ingestion_service", "IngestionService"),
    "ingestion_service": ("core.services.ingestion_service", "ingestion_service"),
    "BookDetailsService": ("core.services.book_details_service", "BookDetailsService"),
    "book_details_service": ("core.services.book_details_service", "book_details_service"),
    "ChatService": ("core.services.chat_service", "ChatService"),
    "chat_service": ("core.services.chat_service", "chat_service"),
    "group_sessions_chronologically": ("core.services.chat_service", "group_sessions_chronologically"),
    "FlashcardService": ("core.services.planner_service", "FlashcardService"),
    "planner_service": ("core.services.planner_service", "planner_service"),
    "SummarizerService": ("core.services.summarizer_service", "SummarizerService"),
    "summarizer_service": ("core.services.summarizer_service", "summarizer_service"),
}

__all__ = list(_EXPORTS.keys())


def __getattr__(name: str):
    target = _EXPORTS.get(name)
    if target is None:
        raise AttributeError(f"module 'core.services' has no attribute {name!r}")
    mod_name, attr_name = target
    value = getattr(importlib.import_module(mod_name), attr_name)
    globals()[name] = value
    return value
