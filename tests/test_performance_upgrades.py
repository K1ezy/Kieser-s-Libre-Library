import asyncio
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image

from core.ai_engine.llm_engine import TarsEngine
from core.utils.assets import static_url
from core.utils.cover_manager import CoverManager


class TestPerformanceUpgradesPF(unittest.IsolatedAsyncioTestCase):
    async def test_llm_queue_reports_position_and_runs_both_requests_pf2(self):
        engine = TarsEngine()
        engine.provider = "local"
        engine._db_loaded = True
        engine._avg_generation_seconds = 10.0

        def _fake_stream(**_kwargs):
            import time
            time.sleep(0.08)
            yield {"choices": [{"delta": {"content": "hello"}}]}

        engine.llm = type("FakeLLM", (), {"create_chat_completion": staticmethod(_fake_stream)})()
        positions = []

        async def _consume(label):
            out = []
            async for tok in engine.stream_response(
                [{"role": "user", "content": label}],
                on_queue_update=lambda pos, est: positions.append((label, pos, est)),
            ):
                out.append(tok)
            return "".join(out)

        with patch.object(engine, "load_model", lambda: None):
            t1 = asyncio.create_task(_consume("first"))
            await asyncio.sleep(0.01)
            t2 = asyncio.create_task(_consume("second"))
            r1, r2 = await asyncio.gather(t1, t2)

        self.assertEqual(r1, "hello")
        self.assertEqual(r2, "hello")
        self.assertTrue(any(lbl == "second" and pos >= 1 for lbl, pos, _ in positions))
        self.assertEqual(engine.queue_depth, 0)

    def test_webp_thumbnail_generation_pf3(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "cover.jpg"
            Image.new("RGB", (600, 900), color=(40, 50, 120)).save(src, format="JPEG")
            thumb = CoverManager.generate_webp_thumbnail(src)
            self.assertIsNotNone(thumb)
            assert thumb is not None
            self.assertTrue(thumb.exists())
            with Image.open(thumb) as im:
                self.assertEqual(im.format, "WEBP")
                self.assertLessEqual(im.width, 240)
                self.assertLessEqual(im.height, 360)

    def test_no_external_google_fonts_pf4(self):
        theme_src = Path("ui/theme.py").read_text(encoding="utf-8")
        self.assertNotIn("fonts.googleapis.com", theme_src)
        self.assertNotIn("fonts.gstatic.com", theme_src)

    def test_static_url_appends_content_hash_pf5(self):
        url = static_url("/static/Libre-Library_icon.svg")
        self.assertIn("?v=", url)
        self.assertEqual(len(url.split("?v=")[1]), 8)

    def test_attendance_qr_pass_has_no_5s_db_poll_pf6(self):
        src = Path("components/attendance/qr_pass.py").read_text(encoding="utf-8")
        self.assertNotIn("periodic_attendance_sync", src)
        self.assertNotIn("ui.timer(5.0", src)


if __name__ == "__main__":
    unittest.main()
