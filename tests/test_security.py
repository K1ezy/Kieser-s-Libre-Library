import unittest
from pathlib import Path
from core.config import settings
from core.services.ingestion_service import IngestionService
from core.utils.security_utils import is_valid_book_id, SAFE_BOOK_ID_PATTERN

class TestSecurity(unittest.TestCase):
    """Verifies security controls against path traversal, file manipulation, and privilege escalation."""

    def setUp(self):
        self.id_regex = SAFE_BOOK_ID_PATTERN
        self.books_dir = settings.BOOKS_INFO_DIR

    def test_book_id_regex_blocks_path_traversal(self):
        """Malicious book IDs with directory navigation sequences must fail validation."""
        malicious_ids = [
            "../../etc/passwd",
            "../secret.txt",
            "..\\..\\windows\\system32",
            "/absolute/root/path",
            "book_id/subfolder",
            "book;rm -rf /",
            "book`whoami`",
            "book\x00nullbyte",
            "..",
            ".",
            "book/../other",
            "   ",
            ""
        ]
        for bad_id in malicious_ids:
            self.assertFalse(
                is_valid_book_id(bad_id),
                f"Malicious ID '{bad_id}' must be rejected by ID validator."
            )

    def test_book_id_regex_accepts_valid_ids(self):
        """Valid book IDs containing alphanumerics, underscores, dashes, and catalog formatting must pass."""
        valid_ids = [
            "book_123",
            "Clean-Code-99",
            "python_guide",
            "42",
            "ABC_def-123_XYZ",
            "The_Complete_Witcher__The_Last___Andrzej_Sapkowski_(1)_ba93",
            "inventwithpython_3rd_(1)_6c1d",
            "Moby_Dick;_Or,_The_Whale_by_Herman_Melville_5da7",
            "The_Little_Prince_Antoine-de-Saint-Exupér-y_e635",
            "Wuthering-Heights_Emily_Brontë_dfcd"
        ]
        for good_id in valid_ids:
            self.assertTrue(
                is_valid_book_id(good_id),
                f"Valid ID '{good_id}' should be accepted by ID validator."
            )

    def test_path_confinement_under_books_dir(self):
        """Ensures Path.is_relative_to correctly prevents paths escaping the books directory."""
        valid_target = (self.books_dir / "valid_book_folder").resolve()
        self.assertTrue(
            valid_target.is_relative_to(self.books_dir),
            "Target folder inside books_dir must pass is_relative_to check."
        )

        escaped_target = (self.books_dir / ".." / "system_file").resolve()
        self.assertFalse(
            escaped_target.is_relative_to(self.books_dir),
            "Escaped path outside books_dir must fail is_relative_to check."
        )

    def test_filename_sanitization(self):
        """IngestionService._sanitize_filename must strip directory separators."""
        service = IngestionService()
        dirty_names = [
            "../../malicious.pdf",
            "..\\..\\system32\\calc.exe",
            "foo/bar/baz.epub",
            "safe_book.pdf"
        ]
        for dirty in dirty_names:
            clean = service._sanitize_filename(dirty)
            self.assertNotIn("/", clean, "Sanitized filename must not contain forward slash.")
            self.assertNotIn("\\", clean, "Sanitized filename must not contain backslash.")
            self.assertNotIn("..", clean, "Sanitized filename must not contain '..'.")

class TestSelfRegistrationRole(unittest.IsolatedAsyncioTestCase):
    """Public signup must never grant a staff role (S2)."""

    async def test_register_student_ignores_requested_role(self):
        from unittest.mock import AsyncMock
        from core.database.repositories.user_repository import UserRepository

        repo = UserRepository()
        repo.create_user = AsyncMock(return_value={"id": "u1", "role": "student"})
        await repo.register_student(
            username="mallory", email="m@x.edu", password="longenough",
            role="admin", admin_code="letmein", hashed_password="$2b$fake",
        )
        kwargs = repo.create_user.call_args.kwargs
        self.assertEqual(kwargs["role"], "student")
        for leaked in ("admin_code", "hashed_password"):
            self.assertNotIn(leaked, kwargs)

    def test_signup_page_has_no_role_picker_or_first_user_admin(self):
        source = Path("ui/pages/auth.py").read_text(encoding="utf-8")
        self.assertNotIn("'admin': 'System Administrator'", source)
        self.assertNotIn("user_count == 0", source)


class TestCorsPolicy(unittest.TestCase):
    def test_cors_has_no_wildcard_origin_regex(self):
        """Credentialed CORS must list exact origins, never a pattern such as *.ngrok-free.app (S4)."""
        source = Path("main.py").read_text(encoding="utf-8")
        self.assertNotIn("allow_origin_regex", source)


class TestHardeningS10(unittest.TestCase):
    def test_python_jose_removed(self):
        for rel in ("core/auth/jwt_handler.py", "requirements.txt", "requirements-ci.txt"):
            txt = Path(rel).read_text(encoding="utf-8")
            self.assertNotIn("python-jose", txt)
            self.assertNotIn("from jose", txt)

    def test_explain_endpoint_wraps_passage_in_delimiters(self):
        src = Path("core/external_api/annotations_router.py").read_text(encoding="utf-8")
        self.assertIn("<highlighted_passage>", src)
        self.assertIn("untrusted source text", src)


if __name__ == "__main__":
    unittest.main()
