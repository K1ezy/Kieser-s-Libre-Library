"""Regression tests for Phases 9 & 10: UX polish, Command Palette, URL state, Reader & CSV import."""
import pathlib
import unittest
from unittest.mock import AsyncMock, MagicMock

from core.services.user_import_service import import_users_from_csv, parse_bulk_users_csv

ROOT = pathlib.Path(__file__).resolve().parents[1]


class TestUxAndQoL(unittest.IsolatedAsyncioTestCase):
    def test_command_palette_wired_in_keyboard_navigation(self):
        js = (ROOT / "static" / "js" / "keyboard_navigation.js").read_text(encoding="utf-8")
        self.assertIn("openCommandPalette", js)
        self.assertIn("libre-palette-modal", js)
        self.assertIn("/books?q=", js)

    def test_catalog_persists_query_params_and_uses_actionable_empty_state(self):
        src = (ROOT / "ui" / "pages" / "book_collection.py").read_text(encoding="utf-8")
        self.assertIn("_sync_url_query", src)
        self.assertIn("history.replaceState", src)
        self.assertIn("EmptyState(", src)
        self.assertIn("Add books", src)
        self.assertIn("Ask a librarian", src)

    def test_reader_has_jump_to_highlight_and_export_annotations(self):
        src = (ROOT / "ui" / "pages" / "reader_interface.py").read_text(encoding="utf-8")
        self.assertIn("jump_to_last_highlight", src)
        self.assertIn("export_annotations_md", src)
        self.assertIn("generate_annotations_markdown", src)

    def test_parse_bulk_users_csv_validates_and_generates_temp_passwords(self):
        csv_text = (
            "email,username,name,institutional_id,role,password\n"
            "ana@school.edu,ana,Ana Reyes,26-00012,student,\n"
            "prof@school.edu,prof,Prof Cruz,26-00099,faculty,StrongPass2026!\n"
            "bad-email,x,Bad,26-00001,student,\n"
            "evil@school.edu,evil,Evil,26-00002,superadmin,\n"
            "weak@school.edu,weak,Weak,26-00003,student,short\n"
            "ana@school.edu,ana2,Dup,26-00013,student,\n"
        )
        records, errors = parse_bulk_users_csv(csv_text)
        self.assertEqual(len(records), 2)
        self.assertTrue(records[0]["generated_password"])
        self.assertGreaterEqual(len(records[0]["password"]), 12)
        self.assertFalse(records[1]["generated_password"])
        self.assertEqual(records[1]["role"], "faculty")
        self.assertEqual(len(errors), 4)

    async def test_import_users_from_csv_skips_existing_and_creates_new(self):
        repo = MagicMock()
        repo.get_user_by_email = AsyncMock(side_effect=[{"id": "1"}, None])
        repo.create_user = AsyncMock(return_value="new-id-2")

        csv_text = (
            "email,name,role\n"
            "existing@school.edu,Existing User,student\n"
            "new@school.edu,New Student,student\n"
        )
        summary = await import_users_from_csv(csv_text, user_repo=repo)
        self.assertEqual(summary["created"], 1)
        self.assertEqual(summary["skipped"], 1)
        self.assertEqual(len(summary["temporary_passwords"]), 1)
        self.assertEqual(summary["temporary_passwords"][0]["email"], "new@school.edu")
        repo.create_user.assert_awaited_once()


if __name__ == "__main__":
    unittest.main()
