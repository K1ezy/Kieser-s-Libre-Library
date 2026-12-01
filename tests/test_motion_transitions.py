import unittest
from pathlib import Path

from ui.theme import GLOBAL_THEME_STYLES, _render_theme_head_html


ROOT = Path(__file__).resolve().parents[1]


class TestMotionAndTransitions(unittest.TestCase):
    def test_css_uses_gpu_enter_exit_and_avoids_mpa_view_transition_flash(self):
        css = (ROOT / "static" / "css" / "app.css").read_text(encoding="utf-8")
        self.assertIn("--motion-fast: 120ms;", css)
        self.assertIn("--motion-base: 180ms;", css)
        # Cross-document @view-transition snapshots NiceGUI's empty pre-WebSocket shell as a white flash.
        self.assertNotIn("@view-transition {", css)
        self.assertIn("#main-content.libre-page-pending", css)
        self.assertIn("#main-content.libre-page-ready", css)
        self.assertIn("#main-content.libre-page-leaving", css)
        self.assertIn(".libre-nav-bar", css)
        self.assertIn("transform: scaleX(0.78);", css)
        self.assertIn("#main-content.libre-page-pending,", css)

    def test_theme_head_paints_surface_immediately_and_injects_nav_hook(self):
        self.assertIn("background-color:#f8fafc !important;", GLOBAL_THEME_STYLES)
        self.assertIn("background-color:#0f172a !important;", _render_theme_head_html("dark"))
        self.assertIn("__libreNavBarInstalled", GLOBAL_THEME_STYLES)
        self.assertIn("libre-page-leaving", GLOBAL_THEME_STYLES)
        self.assertIn("data-libre-nav", GLOBAL_THEME_STYLES)
        self.assertIn("pageshow", GLOBAL_THEME_STYLES)

    def test_protected_page_injects_theme_head_before_auth_and_reveals_on_render(self):
        main_src = (ROOT / "main.py").read_text(encoding="utf-8")
        head_idx = main_src.index("apply_theme_head()")
        auth_idx = main_src.index("if not await check_auth(")
        self.assertLess(head_idx, auth_idx, "apply_theme_head() must run before check_auth() to avoid white flash")
        self.assertIn("libre-page-pending", main_src)
        self.assertIn("libre-page-ready", main_src)

    def test_sidebar_hides_drawer_smoothly_without_snap_visibility_kill(self):
        sidebar_src = (ROOT / "components" / "sidebar.py").read_text(encoding="utf-8")
        self.assertNotIn("drawer.set_visibility(False)", sidebar_src)
        self.assertNotIn("transition-all", sidebar_src)
        self.assertIn("drawer.hide()", sidebar_src)
        self.assertIn('data-libre-nav="{target}"', sidebar_src)

    def test_header_pins_and_animates_menus(self):
        header_src = (ROOT / "components" / "header.py").read_text(encoding="utf-8")
        self.assertIn("libre-app-header", header_src)
        self.assertIn('transition-show="jump-down"', header_src)
        self.assertIn('transition-hide="jump-up"', header_src)
        self.assertIn('transition-duration="160"', header_src)
        self.assertIn('data-libre-nav="/profile"', header_src)

    def test_mobile_layout_overlays_and_chat_header_consistency(self):
        css = (ROOT / "static" / "css" / "app.css").read_text(encoding="utf-8")
        header_src = (ROOT / "components" / "header.py").read_text(encoding="utf-8")
        chat_src = (ROOT / "ui" / "pages" / "chat.py").read_text(encoding="utf-8")
        history_src = (ROOT / "components" / "chat" / "history_drawer.py").read_text(encoding="utf-8")
        planner_src = (ROOT / "ui" / "pages" / "planner.py").read_text(encoding="utf-8")
        reader_src = (ROOT / "ui" / "pages" / "reader_interface.py").read_text(encoding="utf-8")

        self.assertIn("overflow-x: clip;", css)
        self.assertIn("overflow-x: clip !important;", css)
        self.assertNotIn("overflow-x: hidden !important;\n    overflow-y: visible !important;", css)
        self.assertIn("animation: libre-page-enter var(--motion-base) var(--motion-ease-out) backwards;", css)
        self.assertIn("h-[calc(4rem+env(safe-area-inset-top,0px))]", header_src)
        self.assertIn("hidden sm:inline", header_src)
        self.assertIn("header(drawer_reference=drawer)", chat_src)
        self.assertNotIn("with ui.header()", chat_src)
        self.assertIn("flex-wrap sm:flex-nowrap", chat_src)
        self.assertIn("overlay elevated behavior=mobile", history_src)
        self.assertIn("sm:bottom-20", planner_src)
        self.assertIn("shrink-0 sm:flex-1 sm:min-w-0", reader_src)
        self.assertIn('aria-label="Reader options"', reader_src)
        self.assertIn("e.stopPropagation(); window.__libreReaderStep", reader_src)
        self.assertIn("window.__libreFocusReader", reader_src)
        self.assertIn("id=reader-prev-btn", reader_src)
        self.assertIn("id=reader-next-btn", reader_src)
        pdf_js = (ROOT / "static" / "pdf-viewer" / "script.js").read_text(encoding="utf-8")
        epub_js = (ROOT / "static" / "epub-viewer" / "script.js").read_text(encoding="utf-8")
        self.assertIn("READER_FOCUS", pdf_js)
        self.assertIn("READER_FOCUS", epub_js)


if __name__ == "__main__":
    unittest.main()
