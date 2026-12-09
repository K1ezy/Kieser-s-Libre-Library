"""Regression tests for mobile-first reader navigation across PDF, EPUB, and native prose."""

from pathlib import Path
import unittest


REPO_ROOT = Path(__file__).resolve().parents[1]


class TestReaderNavigationOfflineAndA11y(unittest.TestCase):
    def test_shared_nav_and_viewers_have_zero_external_cdns(self):
        files = [
            REPO_ROOT / 'static' / 'css' / 'reader_nav.css',
            REPO_ROOT / 'static' / 'js' / 'reader_nav.js',
            REPO_ROOT / 'static' / 'pdf-viewer' / 'index.html',
            REPO_ROOT / 'static' / 'epub-viewer' / 'index.html',
        ]
        for path in files:
            text = path.read_text(encoding='utf-8')
            self.assertNotIn('http://', text, f'Unexpected external http:// reference in {path}')
            self.assertNotIn('https://', text, f'Unexpected external https:// reference in {path}')

    def test_reader_nav_css_enforces_handheld_ergonomics(self):
        css = (REPO_ROOT / 'static' / 'css' / 'reader_nav.css').read_text(encoding='utf-8')
        self.assertIn('touch-action: none;', css)
        self.assertIn('env(safe-area-inset-bottom', css)
        self.assertIn('font-size: 16px;', css)
        self.assertIn('prefers-reduced-motion: reduce', css)
        self.assertIn('min-width: 44px;', css)
        self.assertIn('min-height: 44px;', css)

    def test_reader_nav_js_supports_scrubber_jump_back_and_shortcuts(self):
        js = (REPO_ROOT / 'static' / 'js' / 'reader_nav.js').read_text(encoding='utf-8')
        self.assertIn('window.LibreReaderNav', js)
        self.assertIn('Return to p.', js)
        self.assertIn("e.key === 'Home'", js)
        self.assertIn("e.key === 'End'", js)
        self.assertIn("e.key === 'g' || e.key === 'G'", js)
        self.assertIn("e.key === 'c' || e.key === 'C'", js)
        self.assertIn('preventScroll: true', js)
        self.assertIn('function submitJump(', js)
        self.assertIn('function parsePageInput(', js)
        self.assertIn("e.key === 'Enter'", js)

    def test_pdf_viewer_supports_instant_long_jumps_and_outline_toc(self):
        html = (REPO_ROOT / 'static' / 'pdf-viewer' / 'index.html').read_text(encoding='utf-8')
        js = (REPO_ROOT / 'static' / 'pdf-viewer' / 'script.js').read_text(encoding='utf-8')
        self.assertIn('/static/css/reader_nav.css', html)
        self.assertIn('/static/js/reader_nav.js', html)
        self.assertIn('id="page-scrubber"', html)
        self.assertIn('id="jump-popover"', html)
        self.assertIn('novalidate', html)
        self.assertIn('enterkeyhint="go"', html)
        self.assertIn('id="toc-drawer"', html)
        self.assertIn("behavior: useInstant ? 'instant' : 'smooth'", js)
        self.assertIn('pendingResizeJump', js)
        self.assertIn('doc.getOutline()', js)

    def test_epub_viewer_supports_page_jump_and_chapter_toc(self):
        html = (REPO_ROOT / 'static' / 'epub-viewer' / 'index.html').read_text(encoding='utf-8')
        js = (REPO_ROOT / 'static' / 'epub-viewer' / 'script.js').read_text(encoding='utf-8')
        self.assertIn('/static/css/reader_nav.css', html)
        self.assertIn('/static/js/reader_nav.js', html)
        self.assertIn('id="page-scrubber"', html)
        self.assertIn('id="jump-popover"', html)
        self.assertIn('novalidate', html)
        self.assertIn('enterkeyhint="go"', html)
        self.assertIn('id="toc-drawer"', html)
        theme_js = (REPO_ROOT / 'static' / 'epub-viewer' / 'theme.js').read_text(encoding='utf-8')
        self.assertIn('function goToPage(', js)
        self.assertIn('displayWithResizeGuard', js)
        self.assertIn('book.loaded.navigation', js)
        self.assertIn('applyResponsiveMediaRules', theme_js)
        self.assertIn('max-width', theme_js)

    def test_reader_interface_wires_prose_nav_and_v210_viewers(self):
        src = (REPO_ROOT / 'ui' / 'pages' / 'reader_interface.py').read_text(encoding='utf-8')
        self.assertIn('def jump_to_page(', src)
        self.assertIn('id=prose-bottom-nav', src)
        self.assertIn('READER_IMMERSIVE', src)
        self.assertIn('/static/pdf-viewer/index.html?v=2.1.2', src)
        self.assertIn('/static/epub-viewer/index.html?v=2.1.3', src)


if __name__ == '__main__':
    unittest.main()
