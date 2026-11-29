import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

from core.auth import (
    AuthError,
    SignupForm,
    change_password,
    current_user,
    register_student,
    require,
    sign_in,
    sign_out,
)
from core.auth.entry_gate import grant_matches, is_session_within_timeouts
from core.security.rbac_policy import Permission


class TestAuthServiceInterfaceAU1(unittest.IsolatedAsyncioTestCase):
    async def test_sign_in_and_sign_out_everywhere(self):
        fake_user = {
            "id": "u-100",
            "username": "student1",
            "role": "student",
            "session_version": 1,
            "name": "Student One",
        }
        fake_mongo = MagicMock()
        fake_mongo.users.authenticate_user = AsyncMock(return_value=fake_user)
        fake_mongo.users.update_user_last_login = AsyncMock()
        fake_mongo.users.revoke_user_sessions = AsyncMock(return_value=True)

        fake_app = MagicMock()
        fake_app.storage.user = {}
        fake_ctx = MagicMock()
        fake_ctx.client.tab_id = "tab-abc"

        with patch("core.auth.service.mongo_db", fake_mongo), \
             patch("core.auth.jwt_handler.app", fake_app), \
             patch("core.auth.service.app", fake_app), \
             patch("nicegui.context", fake_ctx):
            user, grant = await sign_in("24-00001", "StrongPass123!", shared_device=True, client_ip="10.0.0.1")
            self.assertEqual(user["id"], "u-100")
            self.assertGreater(len(grant), 20)
            self.assertTrue(fake_app.storage.user.get("shared_device"))

            await sign_out(everywhere=True)
            fake_mongo.users.revoke_user_sessions.assert_awaited_once_with("u-100")
            self.assertNotIn("user_id", fake_app.storage.user)

    async def test_sign_in_wraps_validation_errors_as_auth_error(self):
        fake_mongo = MagicMock()
        fake_mongo.users.authenticate_user = AsyncMock(side_effect=ValueError("Invalid credentials."))
        with patch("core.auth.service.mongo_db", fake_mongo):
            with self.assertRaises(AuthError):
                await sign_in("24-00001", "bad")

    async def test_require_enforces_rbac_permission(self):
        with patch("core.auth.service.session_user_id", AsyncMock(return_value="u1")), \
             patch("core.auth.service.get_current_user_info", return_value={"user_id": "u1", "role": "student"}):
            resolved = await current_user()
            self.assertIsNotNone(resolved)
            self.assertEqual(resolved["id"], "u1")

        with patch("core.auth.service.current_user", AsyncMock(return_value={"id": "u1", "role": "student"})):
            user = await require(Permission.BORROW_BOOKS)
            self.assertEqual(user["id"], "u1")
            with self.assertRaises(PermissionError):
                await require(Permission.MANAGE_RBAC_USERS)

        with patch("core.auth.service.current_user", AsyncMock(return_value=None)):
            with self.assertRaises(AuthError):
                await require(Permission.BORROW_BOOKS)

    async def test_register_student_always_assigns_student(self):
        fake_mongo = MagicMock()
        fake_mongo.users.register_student = AsyncMock(return_value={"id": "u-new", "role": "student"})
        form = SignupForm(
            full_name="Jane Doe",
            institutional_id="25-00123",
            username="janedoe",
            email="jane@nemsu.edu.ph",
            password="MyUniquePassphrase9!",
            program="BSCS",
            year_level="2nd Year",
        )
        with patch("core.auth.service.mongo_db", fake_mongo):
            created = await register_student(form)
        self.assertEqual(created["role"], "student")
        fake_mongo.users.register_student.assert_awaited_once()

    async def test_change_password_raises_auth_error_on_failure(self):
        fake_mongo = MagicMock()
        fake_mongo.users.change_user_password = AsyncMock(return_value=(False, "Incorrect current password"))
        with patch("core.auth.service.mongo_db", fake_mongo):
            with self.assertRaises(AuthError):
                await change_password("u1", "wrong", "NewStrongPass9!")

    def test_no_production_module_outside_core_auth_imports_bcrypt(self):
        root = Path(__file__).resolve().parents[1]
        offenders = []
        for folder in ("core", "ui", "components", "tools"):
            for py_file in (root / folder).rglob("*.py"):
                rel = py_file.relative_to(root).as_posix()
                if rel.startswith("core/auth/"):
                    continue
                if "import bcrypt" in py_file.read_text(encoding="utf-8"):
                    offenders.append(rel)
        self.assertEqual(offenders, [], f"Modules outside core/auth/ must not import bcrypt: {offenders}")


class TestSessionModesAndTimeoutsAU2(unittest.TestCase):
    def test_personal_device_survives_reload_within_timeouts(self):
        now = 1_700_000_000.0
        stored = {
            "user_id": "u1",
            "shared_device": False,
            "issued_at": now - 600,
            "last_active_at": now - 120,
            "auth_tab_id": "tab-one",
            "auth_grant": "secret",
        }
        # Reload clears continuing=False and may get a new tab_id; personal device still passes!
        self.assertTrue(grant_matches(stored, "tab-reloaded", "", False, now=now))
        # Idle > 30 minutes expires
        self.assertFalse(is_session_within_timeouts(stored, now=now + 1801))
        self.assertFalse(grant_matches(stored, "tab-reloaded", "", False, now=now + 1801))
        # Absolute > 12 hours expires even if active recently
        old_session = {**stored, "issued_at": now - (12 * 3600 + 10), "last_active_at": now - 5}
        self.assertFalse(is_session_within_timeouts(old_session, now=now))

    def test_shared_device_signs_out_on_reload_or_new_tab(self):
        now = 1_700_000_000.0
        stored = {
            "user_id": "u1",
            "shared_device": True,
            "issued_at": now - 60,
            "last_active_at": now - 10,
            "auth_tab_id": "tab-one",
            "auth_grant": "random-secret",
        }
        self.assertTrue(grant_matches(stored, "tab-one", "random-secret", True, now=now))
        self.assertFalse(grant_matches(stored, "tab-one", "random-secret", False, now=now))
        self.assertFalse(grant_matches(stored, "tab-two", "random-secret", True, now=now))
        self.assertFalse(grant_matches(stored, "tab-one", "wrong", True, now=now))


if __name__ == "__main__":
    unittest.main()
