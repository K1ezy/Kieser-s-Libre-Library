"""Regression checks for event-loop responsiveness during local AI work."""

import asyncio
import threading
import time
import unittest
from unittest.mock import patch

from core.ai_engine.llm_engine import TarsEngine
from core.ai_engine.rag_pipeline import tars_archive
from core.services.chat_service import chat_service


class TestLocalConcurrency(unittest.IsolatedAsyncioTestCase):
    async def test_rag_search_does_not_block_other_clients(self):
        started = threading.Event()
        release = threading.Event()

        def slow_search(**_kwargs):
            started.set()
            release.wait(timeout=2)
            return []

        with patch.object(tars_archive, "search_with_metadata", side_effect=slow_search):
            task = asyncio.create_task(chat_service.perform_rag_search("concurrent readers"))
            try:
                await asyncio.sleep(0.05)
                self.assertTrue(started.is_set())
                self.assertFalse(task.done(), "Synchronous RAG work blocked the event loop")
            finally:
                release.set()
                await task

    async def test_two_local_generations_share_one_model_safely(self):
        class FakeModel:
            def __init__(self):
                self.active = 0
                self.peak = 0
                self.guard = threading.Lock()

            def create_chat_completion(self, **_kwargs):
                with self.guard:
                    self.active += 1
                    self.peak = max(self.peak, self.active)
                try:
                    time.sleep(0.08)
                    yield {"choices": [{"delta": {"content": "ready"}}]}
                finally:
                    with self.guard:
                        self.active -= 1

        engine = TarsEngine()
        engine.provider = "local"
        engine._db_loaded = True
        engine.llm = FakeModel()

        async def collect():
            return [part async for part in engine.stream_response([{"role": "user", "content": "hi"}])]

        first, second = await asyncio.gather(collect(), collect())
        self.assertEqual(first, ["ready"])
        self.assertEqual(second, ["ready"])
        self.assertEqual(engine.llm.peak, 1)
