import asyncio
import logging
import time
from typing import Optional

from core.database.mongo_manager import mongo_db
from core.config import settings
from core.ai_engine.llm_engine import tars_engine

logger = logging.getLogger("APP_STARTUP")

_background_warmup_task: Optional[asyncio.Task] = None


async def _background_ai_warmup() -> None:
    """
    Non-blocking background worker to prewarm common UI pages, ChromaDB, and LLM settings
    without ever stalling the main UI event loop or port binding.
    """
    t0 = time.time()
    try:
        # 1. Pre-import the two most-visited entry pages in the background
        import importlib
        for mod_name in ("ui.pages.auth", "ui.pages.home", "ui.pages.book_collection"):
            await asyncio.to_thread(importlib.import_module, mod_name)

        # 2. Prewarm ChromaDB collection and load BM25 disk cache
        from core.ai_engine.rag_pipeline import tars_archive
        await asyncio.to_thread(tars_archive.ensure_initialized)
        logger.info(f"[Startup] TARS ChromaDB & BM25 cache verified in {time.time() - t0:.3f}s.")

        # Warm query models before the first chat while the UI starts independently.
        if settings.AI_WARMUP_ON_STARTUP:
            try:
                await asyncio.to_thread(tars_archive.warmup_retrieval)
                logger.info("[Startup] TARS retrieval models ready in %.3fs.", time.time() - t0)
            except Exception as exc:
                logger.warning("[Startup] TARS retrieval warm-up note: %s", exc)
            await asyncio.to_thread(tars_engine.ensure_loaded)
            logger.info(f"[Startup] TARS LLM Engine ready in {time.time() - t0:.3f}s.")

        # Bulk embedding is opt-in on a shared local server; staff can re-index in Admin.
        if settings.AUTO_INDEX_ON_STARTUP:
            from core.services.background_indexer import get_background_indexer
            books_col = mongo_db.db["books"] if mongo_db.db is not None else None
            indexer = get_background_indexer(tars_archive, books_col)
            indexer.start_non_blocking()
            logger.info("[Startup] Background indexer started.")
    except Exception as exc:
        logger.warning(f"[Startup] Background AI warm-up note: {exc}")


async def init_app_startup() -> float:
    """
    Ultra-fast application startup initializer.
    Initializes database connections and delegates all RAG chunking and model loading
    to non-blocking background workers so the login and dashboard UI render in < 1 second.
    Returns the elapsed startup time in seconds.
    """
    global _background_warmup_task
    start_time = time.time()
    logger.info("Initializing Libre-Library fast startup sequence...")

    # 1. Initialize MongoDB connection (sub-100ms)
    await mongo_db.initialize()

    # 2. Load dynamic DB settings for LLM engine (sub-50ms)
    await tars_engine.ensure_db_settings_loaded()

    # 3. Spawn completely non-blocking background worker for ChromaDB and RAG indexing
    _background_warmup_task = asyncio.create_task(_background_ai_warmup())

    elapsed = time.time() - start_time
    logger.info(f"✅ Libre-Library boot completed in {elapsed:.3f}s (Interactive in < 1.0s).")
    return elapsed


async def shutdown_app() -> None:
    """Graceful shutdown lifecycle for databases, workers, and background threads."""
    logger.info("Shutting down Libre-Library services...")
    global _background_warmup_task

    # 1. Stop background indexer if running
    try:
        import sys
        if "core.services.background_indexer" in sys.modules:
            from core.services.background_indexer import get_background_indexer
            indexer = get_background_indexer()
            if indexer and indexer.is_running:
                indexer.request_stop()
    except Exception as exc:
        logger.warning("Background indexer stop notice: %s", exc)

    # 2. Cancel warmup task if still active
    if _background_warmup_task and not _background_warmup_task.done():
        _background_warmup_task.cancel()

    # 3. Close database connections and LLM handles
    try:
        await mongo_db.close()
    except Exception as exc:
        logger.warning("MongoDB shutdown notice: %s", exc)

    try:
        await tars_engine.close()
    except Exception as exc:
        logger.warning("LLM engine shutdown notice: %s", exc)

    logger.info("Libre-Library shutdown complete.")
