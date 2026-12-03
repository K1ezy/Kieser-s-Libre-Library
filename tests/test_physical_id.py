"""Unit tests for secure physical ID storage, path safety, and RBAC route protection."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core.utils import media_handler


class TestPhysicalIDStorage(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.id_dir = Path(self.tmp.name) / "user_ids"
        self.id_dir.mkdir(parents=True, exist_ok=True)
        self.patcher = patch.object(media_handler, "USER_ID_DIR", self.id_dir)
        self.patcher.start()
        self.addCleanup(self.patcher.stop)

    def test_save_and_resolve_front_and_back_ids(self):
        jpeg_bytes = b"\xff\xd8\xff\xe0\x00\x10JFIFfront"
        png_bytes = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rback"
        webp_bytes = b"RIFF\x10\x00\x00\x00WEBPdata"
        ok_f, _, url_f = media_handler.save_user_physical_id("user-42", "front", "card_front.jpg", jpeg_bytes)
        ok_b, _, url_b = media_handler.save_user_physical_id("user-42", "back", "card_back.png", png_bytes)
        self.assertTrue(ok_f and ok_b)
        self.assertTrue(url_f.startswith("/protected_ids/user-42/front?t="))
        self.assertTrue(url_b.startswith("/protected_ids/user-42/back?t="))

        p_f = media_handler.resolve_user_physical_id_path("user-42", "front")
        p_b = media_handler.resolve_user_physical_id_path("user-42", "back")
        self.assertIsNotNone(p_f)
        self.assertIsNotNone(p_b)
        self.assertEqual(p_f.read_bytes(), jpeg_bytes)
        self.assertEqual(p_b.read_bytes(), png_bytes)

        # Replacing front with .webp removes stale .jpg
        ok_f2, _, _ = media_handler.save_user_physical_id("user-42", "front", "new_front.webp", webp_bytes)
        self.assertTrue(ok_f2)
        self.assertFalse((self.id_dir / "user-42_front.jpg").exists())
        self.assertEqual(media_handler.resolve_user_physical_id_path("user-42", "front").suffix, ".webp")

    def test_rejects_invalid_side_oversize_and_path_traversal(self):
        ok, _, _ = media_handler.save_user_physical_id("user-42", "sideways", "a.jpg", b"abc")
        self.assertFalse(ok)
        ok_big, _, _ = media_handler.save_user_physical_id("user-42", "front", "huge.jpg", b"x" * (6 * 1024 * 1024))
        self.assertFalse(ok_big)
        self.assertIsNone(media_handler.resolve_user_physical_id_path("../etc/passwd", "front"))
        self.assertIsNone(media_handler.resolve_user_physical_id_path("user-42", "other"))

    def test_protected_ids_route_enforces_owner_or_staff_rbac(self):
        main_src = (Path(__file__).resolve().parents[1] / "main.py").read_text(encoding="utf-8")
        self.assertIn("@app.get('/protected_ids/{target_user_id}/{side}'", main_src)
        self.assertIn("status_code=401", main_src)
        self.assertIn("status_code=403", main_src)
        self.assertIn("role not in ('admin', 'librarian')", main_src)
        self.assertIn("verify_physical_id_signature", main_src)
        self.assertIn("sec_fetch_dest == 'document'", main_src)

    def test_signed_view_token_binds_viewer_side_and_expiry(self):
        from urllib.parse import parse_qs, urlparse

        signed = media_handler.sign_physical_id_view_url("target-1", "front", "viewer-9", ttl_seconds=60)
        parsed = urlparse(signed)
        qs = parse_qs(parsed.query)
        exp = int(qs["exp"][0])
        sig = qs["sig"][0]

        self.assertTrue(media_handler.verify_physical_id_signature("target-1", "front", "viewer-9", exp, sig))
        # Wrong viewer, wrong side, wrong target, or expired token all fail
        self.assertFalse(media_handler.verify_physical_id_signature("target-1", "front", "attacker-2", exp, sig))
        self.assertFalse(media_handler.verify_physical_id_signature("target-1", "back", "viewer-9", exp, sig))
        self.assertFalse(media_handler.verify_physical_id_signature("other-2", "front", "viewer-9", exp, sig))
        self.assertFalse(media_handler.verify_physical_id_signature("target-1", "front", "viewer-9", exp - 120, sig))


if __name__ == "__main__":
    unittest.main()
