"""Regression tests for Phases 6, 7, and 8: Design System, Accessibility (WCAG 2.2 AA), and RWD."""
import pathlib
import re
import unittest

from components.ui import Button, Card, EmptyState, FormField, IconButton, PageHeader, StatTile

ROOT = pathlib.Path(__file__).resolve().parents[1]


class TestDesignSystemAndAccessibility(unittest.TestCase):
    def test_master_design_system_and_css_tokens_exist_fe1_fe3(self):
        master = ROOT / "design-system" / "libre-library" / "MASTER.md"
        self.assertTrue(master.exists(), "FE3 requires design-system/libre-library/MASTER.md")
        master_text = master.read_text(encoding="utf-8")
        self.assertIn("#4F46E5", master_text)

        css = (ROOT / "static" / "css" / "app.css").read_text(encoding="utf-8")
        for token in (
            "--surface:",
            "--surface-raised:",
            "--text:",
            "--text-muted:",
            "--primary:",
            "--danger:",
            "--success:",
            "--border:",
            'data-theme="dark"',
            "clamp(",
            ".libre-prose",
            ".skip-link",
            ".libre-connection-banner",
        ):
            self.assertIn(token, css, f"Missing CSS token/rule: {token}")

    def test_house_components_enforce_icon_button_label_fe2_ax1(self):
        for comp in (Button, IconButton, Card, PageHeader, EmptyState, StatTile, FormField):
            self.assertTrue(callable(comp))
        with self.assertRaises(ValueError):
            IconButton("close", label="   ")

    def test_no_sub_12px_text_or_low_contrast_slate_400_fe4_ax2(self):
        sub12 = []
        slate400 = []
        for folder in ("ui", "components"):
            for path in (ROOT / folder).rglob("*.py"):
                content = path.read_text(encoding="utf-8")
                if re.search(r"text-\[(?:9|10|11)px\]", content):
                    sub12.append(str(path.relative_to(ROOT)))
                if re.search(r"(?<![:\w-])text-slate-400\b", content):
                    slate400.append(str(path.relative_to(ROOT)))
        self.assertEqual(sub12, [], f"FE4: found sub-12px text classes in {sub12}")
        self.assertEqual(slate400, [], f"AX2: found low-contrast text-slate-400 in {slate400}")

    def test_all_icon_only_buttons_have_aria_label_ax1(self):
        pat = re.compile(r"ui\.button\(\s*icon=(['\"])([^'\"]+)\1")
        missing = []
        for folder in ("ui", "components"):
            for path in (ROOT / folder).rglob("*.py"):
                if path.name == "__init__.py" and path.parent.name == "ui":
                    continue
                lines = path.read_text(encoding="utf-8").splitlines()
                for idx, line in enumerate(lines, 1):
                    if pat.search(line):
                        block = "\n".join(lines[idx - 1 : min(len(lines), idx + 4)])
                        if "aria-label" not in block:
                            missing.append(f"{path.relative_to(ROOT)}:{idx}")
        self.assertEqual(missing, [], f"AX1: icon-only buttons missing aria-label: {missing}")

    def test_chat_transcripts_use_aria_live_polite_ax4(self):
        for rel in ("ui/pages/chat.py", "components/chat_floating.py"):
            content = (ROOT / rel).read_text(encoding="utf-8")
            self.assertIn('aria-live="polite"', content, f"AX4: {rel} missing aria-live='polite'")

    def test_favicon_is_svg_not_emoji_fe5(self):
        main_src = (ROOT / "main.py").read_text(encoding="utf-8")
        self.assertNotIn('favicon="📚"', main_src)
        self.assertIn("Libre-Library_icon.svg", main_src)

    def test_pinch_zoom_never_disabled_rw5(self):
        for folder in ("ui", "static"):
            for path in (ROOT / folder).rglob("*"):
                if path.is_file() and path.suffix in (".py", ".html", ".js", ".css"):
                    content = path.read_text(encoding="utf-8", errors="ignore")
                    self.assertNotIn("user-scalable=no", content, f"RW5 violation in {path}")
                    self.assertNotIn("maximum-scale=1", content, f"RW5 violation in {path}")

    def test_sidebar_has_nav_landmark_and_plain_labels(self):
        sidebar_src = (ROOT / "components" / "sidebar.py").read_text(encoding="utf-8")
        self.assertIn("ui.element('nav')", sidebar_src)
        self.assertIn("Catalog", sidebar_src)
        self.assertIn("Add books", sidebar_src)
        self.assertIn("Gate scanner", sidebar_src)


if __name__ == "__main__":
    unittest.main()
