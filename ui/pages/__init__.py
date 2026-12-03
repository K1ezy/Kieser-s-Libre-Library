"""Lazy package exports for ui.pages (PEP 562) so importing one page never loads all 15."""

import importlib

_PAGE_MODULES = {
    "home": "ui.pages.home",
    "upload": "ui.pages.upload",
    "reader": "ui.pages.reader_interface",
    "chat": "ui.pages.chat",
    "book_details": "ui.pages.book_details",
    "book_collection": "ui.pages.book_collection",
    "planner": "ui.pages.planner",
    "summarizer": "ui.pages.summarizer",
    "profile": "ui.pages.profile",
    "admin": "ui.pages.admin",
    "auth": "ui.pages.auth",
}

__all__ = list(_PAGE_MODULES.keys())


def __getattr__(name: str):
    mod_name = _PAGE_MODULES.get(name)
    if mod_name is None:
        raise AttributeError(f"module 'ui.pages' has no attribute {name!r}")
    mod = importlib.import_module(mod_name)
    globals()[name] = mod
    return mod
