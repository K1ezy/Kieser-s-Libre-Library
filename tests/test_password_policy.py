import unittest
from pathlib import Path

from core.auth.passwords import hash_password, validate_password, verify_password


class TestPasswordPolicyS7(unittest.TestCase):
    def test_rejects_short_passwords(self):
        for short in ("", "123456", "short7!", "   a   "):
            with self.subTest(password=short):
                with self.assertRaises(ValueError):
                    validate_password(short)

    def test_rejects_passwords_over_72_utf8_bytes(self):
        with self.assertRaises(ValueError) as ctx:
            validate_password("a" * 73)
        self.assertIn("72", str(ctx.exception))
        # Multi-byte UTF-8 characters count by encoded byte length (25 * 3 = 75 > 72)
        with self.assertRaises(ValueError):
            validate_password("中" * 25)
        # Exactly 72 bytes is accepted
        validate_password("k" * 72)

    def test_rejects_common_passwords_case_insensitively(self):
        for weak in ("password", "Password", "12345678", "123456789", "qwerty123", "admin123", "password1"):
            with self.subTest(weak=weak):
                with self.assertRaises(ValueError):
                    validate_password(weak)

    def test_does_not_strip_whitespace_on_validate_hash_or_verify(self):
        pwd = "  my passphrase  "
        validate_password(pwd)
        hashed = hash_password(pwd)
        self.assertTrue(verify_password(pwd, hashed))
        self.assertFalse(verify_password(pwd.strip(), hashed))

    def test_all_callers_use_shared_policy_and_not_direct_bcrypt(self):
        for rel in (
            "ui/pages/auth.py",
            "core/database/repositories/user_repository.py",
            "tools/bootstrap_admin.py",
        ):
            src = Path(rel).read_text(encoding="utf-8")
            self.assertIn("validate_password", src, f"{rel} must use validate_password")
            self.assertNotIn("import bcrypt", src, f"{rel} must delegate hashing to core.auth.passwords")
        opds_src = Path("core/external_api/opds_router.py").read_text(encoding="utf-8")
        self.assertNotIn("import bcrypt", opds_src)


if __name__ == "__main__":
    unittest.main()
