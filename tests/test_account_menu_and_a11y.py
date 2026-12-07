"""Unit tests for Account Menu doorway quick actions, quota badge, and Accessibility & Settings controls."""

import unittest
from unittest.mock import MagicMock, patch

from ui import theme


class TestAccessibilityThemeHelpers(unittest.TestCase):
    def test_text_scale_and_reduce_motion_persistence_and_sanitization(self):
        fake_storage = {}
        fake_app = MagicMock()
        fake_app.storage.user = fake_storage

        with patch.object(theme, "app", fake_app), patch.object(theme.ui, "run_javascript") as mock_js:
            self.assertEqual(theme.get_text_scale(), "100")
            self.assertFalse(theme.get_reduce_motion())

            self.assertEqual(theme.set_text_scale("120"), "120")
            self.assertEqual(theme.get_text_scale(), "120")
            # Invalid value normalizes safely to '100'
            self.assertEqual(theme.set_text_scale("999"), "100")
            self.assertEqual(theme.get_text_scale(), "100")

            self.assertTrue(theme.set_reduce_motion(True))
            self.assertTrue(theme.get_reduce_motion())
            self.assertFalse(theme.set_reduce_motion(False))
            self.assertFalse(theme.get_reduce_motion())
            self.assertGreaterEqual(mock_js.call_count, 4)

        head_html = theme._render_theme_head_html("dark", text_scale="110", reduce_motion=True)
        self.assertIn("data-text-scale', '110'", head_html)
        self.assertIn("data-reduce-motion', 'true'", head_html)


class TestAccountMenuAndCenterDialog(unittest.TestCase):
    def test_header_account_menu_renders_id_quota_and_doorway_actions(self):
        from nicegui import Client, ui
        from components.header import header

        fake_app = MagicMock()
        fake_app.storage.user = {
            "user_id": "u-student-1",
            "username": "Kieser",
            "name": "Kieser Loren",
            "role": "student",
            "institutional_id": "23-00127",
            "avatar_url": "",
        }
        with Client(ui.page("/")), \
             patch("components.header.app", fake_app), \
             patch("components.header.get_current_user_role", return_value="student"), \
             patch("components.header.ui.timer"):
            header()
            all_els = list(ui.context.client.elements.values())
            testids = {el._props.get("data-testid") for el in all_els}
            texts = " ".join(str(getattr(el, "text", "") or "") for el in all_els)

        self.assertIn("account-menu-quota", testids)
        self.assertIn("account-menu-profile", testids)
        self.assertIn("account-menu-accessibility", testids)
        # No duplicate /profile, /attendance, or Inspect ID buttons in Account Menu
        self.assertNotIn("account-menu-qr-pass", testids)
        self.assertNotIn("account-menu-inspect-id", testids)
        profile_nav_count = sum(1 for el in all_els if el._props.get("data-libre-nav") == "/profile")
        self.assertEqual(profile_nav_count, 1)
        self.assertIn("STUDENT · 23-00127", texts)
        self.assertIn("0 / 3 loans", texts)

    def test_account_center_dialog_renders_a11y_reader_prefs_and_progressive_password(self):
        from nicegui import Client, ui
        from components.account_center_dialog import open_account_center_dialog

        fake_app = MagicMock()
        fake_app.storage.user = {
            "user_id": "u-student-1",
            "username": "Kieser",
            "name": "Kieser Loren",
            "email": "kieser@nemsu.edu.ph",
            "role": "student",
        }
        with Client(ui.page("/")), \
             patch("components.account_center_dialog.app", fake_app), \
             patch("components.account_center_dialog.get_current_user_role", return_value="student"), \
             patch("components.account_center_dialog.ui.timer"):
            open_account_center_dialog()
            all_els = list(ui.context.client.elements.values())
            testids = {el._props.get("data-testid") for el in all_els}

        for expected_tid in (
            "account-center-dialog",
            "a11y-text-scale-toggle",
            "a11y-reduce-motion-switch",
            "a11y-dialog-shortcuts-btn",
            "a11y-reader-theme-select",
            "a11y-reader-font-select",
            "a11y-reader-size-select",
            "account-change-pwd-expansion",
            "account-signout-all-btn",
        ):
            self.assertIn(expected_tid, testids, f"Missing control {expected_tid}")

        # No duplicate Theme toggle or Telemetry Export inside Accessibility & Settings
        self.assertNotIn("a11y-dialog-theme-btn", testids)
        self.assertNotIn("account-export-history-btn", testids)


if __name__ == "__main__":
    unittest.main()
