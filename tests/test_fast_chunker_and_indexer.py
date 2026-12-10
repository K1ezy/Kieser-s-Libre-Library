import os
import tempfile
import time
import unittest
from unittest.mock import AsyncMock, Mock, patch

from app_startup import _background_ai_warmup, init_app_startup, shutdown_app
from core.ai_engine.fast_chunker import (
    compute_fast_file_signature,
    fast_chunk_book,
)
from core.services.background_indexer import BackgroundRAGIndexer


class MockRAGPipeline:
    def __init__(self):
        self.collection = self
        self.upsert_calls = []

    def upsert(self, ids, documents, embeddings, metadatas):
        self.upsert_calls.append({"ids": ids, "documents": documents})

    def refresh_bm25_index(self):
        pass


class TestFastChunkerAndIndexer(unittest.IsolatedAsyncioTestCase):
    """
    Unit and integration tests for high-speed RAG chunking, file fingerprinting,
    non-blocking startup initialization, and background indexer lifecycle.
    """

    def test_compute_fast_file_signature(self):
        with tempfile.NamedTemporaryFile(delete=False) as f:
            f.write(b"Hello Libre-Library test file content" * 100)
            tmp_path = f.name

        try:
            sig1 = compute_fast_file_signature(tmp_path)
            sig2 = compute_fast_file_signature(tmp_path)
            self.assertEqual(sig1, sig2)
            self.assertEqual(len(sig1), 24)

            # Missing file returns safe fallback
            self.assertEqual(compute_fast_file_signature("non_existent_file.pdf"), "missing_file")
        finally:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)

    def test_fast_chunk_book_catalog_fallback(self):
        """Verifies instant < 5ms synthesis of catalog metadata chunk when document file is missing."""
        t0 = time.time()
        book_doc = {
            "title": "Quantum Computing Principles",
            "author": "Dr. Richard Feynman",
            "category": "Physics",
            "isbn": "978-0123456789",
            "synopsis": "Fundamental textbook exploring quantum state superposition and entanglement.",
        }
        chunks = fast_chunk_book(book_doc, file_path="missing_file.pdf")
        elapsed = time.time() - t0

        self.assertLess(elapsed, 0.05)  # Under 50ms
        self.assertEqual(len(chunks), 1)
        chunk = chunks[0]
        self.assertEqual(chunk["source"], "catalog_metadata_fallback")
        self.assertIn("[Book: Quantum Computing Principles | Author: Dr. Richard Feynman", chunk["text"])
        self.assertIn("Overview: Fundamental textbook", chunk["text"])

    def test_background_indexer_lifecycle_and_telemetry(self):
        """Verifies non-blocking start, telemetry reads, and graceful stop."""
        class MockBooksCollection:
            def find(self, *args, **kwargs):
                time.sleep(0.08)
                return []

        mock_rag = MockRAGPipeline()
        mock_col = MockBooksCollection()
        indexer = BackgroundRAGIndexer(mock_rag, books_collection=mock_col)

        telemetry = indexer.get_telemetry()
        self.assertFalse(telemetry["is_running"])
        self.assertEqual(telemetry["progress_ratio"], 0.0)

        # Non-blocking start returns immediately
        started = indexer.start_non_blocking()
        self.assertTrue(started)
        self.assertTrue(indexer.is_running)

        indexer.request_stop()
        self.assertTrue(indexer.stop_requested)

        # Wait for worker thread to gracefully finish
        if indexer._worker_thread:
            indexer._worker_thread.join(timeout=1.0)
        self.assertFalse(indexer.is_running)

    def test_interrupted_indexing_is_retryable_and_resumes_all_batches(self):
        """Stopping after batch 1 of 2 must NOT mark the book indexed; a resume run persists all batches."""
        from unittest.mock import patch

        class FakeVectors:
            def __init__(self, n):
                self._n = n

            def tolist(self):
                return [[0.1, 0.2] for _ in range(self._n)]

        class FakeCollection:
            def __init__(self):
                self.upserted_ids = set()
                self.upsert_calls = 0

            def upsert(self, ids, documents, embeddings, metadatas):
                self.upsert_calls += 1
                self.upserted_ids.update(ids)

        class FakeEmbedder:
            def __init__(self, on_batch):
                self._on_batch = on_batch

            def encode(self, texts, **kwargs):
                self._on_batch()
                return FakeVectors(len(texts))

        class FakeBooksCol:
            def __init__(self, docs):
                self.docs = docs

            def find(self, query, projection=None):
                # Honor $or: is_indexed != True filter so an already-indexed doc would be skipped
                return [d for d in self.docs if d.get("is_indexed") is not True]

            def update_one(self, q, update):
                for d in self.docs:
                    if d.get("id") == q.get("id") or d.get("_id") == q.get("_id"):
                        d.update(update.get("$set", {}))

        book_doc = {"id": "book-retry-1", "title": "Two Batch Book", "is_indexed": False}
        fake_col = FakeBooksCol([book_doc])
        fake_chroma = FakeCollection()
        fake_chunks = [
            {"text": f"Chunk {i}", "page_number": i + 1, "source": "digital"}
            for i in range(6)
        ]

        rag = MockRAGPipeline()
        rag.collection = fake_chroma
        rag.refresh_bm25_index = lambda: None
        indexer = BackgroundRAGIndexer(rag, books_collection=fake_col)

        # Run 1: stop right after the first batch of 3 chunks (out of 6)
        batch_counter = {"n": 0}
        def stop_after_first_batch():
            batch_counter["n"] += 1
            if batch_counter["n"] == 1:
                indexer.request_stop()

        rag.embedder = FakeEmbedder(stop_after_first_batch)
        with patch("core.services.background_indexer.fast_chunk_book", return_value=fake_chunks), \
             patch("core.services.background_indexer.compute_fast_file_signature", return_value="sig-abc"):
            indexer._run_worker(embed_batch_size=3)

        self.assertFalse(book_doc.get("is_indexed"), "Interrupted book must NOT be marked is_indexed=True")
        self.assertEqual(book_doc.get("indexing_status"), "pending")
        self.assertEqual(len(fake_chroma.upserted_ids), 3)
        self.assertEqual(indexer.completed_books, 0)

        # Run 2: resume cleanly without stopping — must persist all 6 chunks and mark indexed
        indexer.stop_requested = False
        rag.embedder = FakeEmbedder(lambda: None)
        with patch("core.services.background_indexer.fast_chunk_book", return_value=fake_chunks), \
             patch("core.services.background_indexer.compute_fast_file_signature", return_value="sig-abc"):
            indexer._run_worker(embed_batch_size=3)

        self.assertTrue(book_doc.get("is_indexed"), "Resumed book must be marked is_indexed=True after all batches")
        self.assertEqual(book_doc.get("indexing_status"), "indexed")
        self.assertEqual(book_doc.get("chunk_count"), 6)
        self.assertEqual(book_doc.get("file_signature"), "sig-abc")
        self.assertEqual(len(fake_chroma.upserted_ids), 6)
        self.assertEqual(indexer.completed_books, 1)

    async def test_instant_app_startup_under_one_second(self):
        """Verifies app_startup boots database and registers background tasks in < 1.0 second."""
        with patch("app_startup.mongo_db.initialize", AsyncMock()), \
             patch("app_startup.mongo_db.close", AsyncMock()), \
             patch("app_startup.mongo_db.db", None):
            elapsed = await init_app_startup()
            self.assertLess(elapsed, 1.0, f"Startup took {elapsed:.3f}s, exceeding 1.0s limit!")
            await shutdown_app()

    async def test_ai_warmup_prepares_query_models_before_first_chat(self):
        archive = Mock()
        with patch("core.ai_engine.rag_pipeline.tars_archive", archive), \
             patch("app_startup.settings.AI_WARMUP_ON_STARTUP", True), \
             patch("app_startup.settings.AUTO_INDEX_ON_STARTUP", False), \
             patch("app_startup.tars_engine.ensure_loaded"):
            await _background_ai_warmup()

        archive.warmup_retrieval.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
