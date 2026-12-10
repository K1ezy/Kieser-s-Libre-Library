"""Tests for Open Graph / social link preview image and metadata."""

from pathlib import Path
import unittest

from PIL import Image

from ui.theme import _render_theme_head_html, _sanitize_origin

REPO_ROOT = Path(__file__).resolve().parent.parent


class TestOpenGraphPreview(unittest.TestCase):
    def test_og_preview_png_exists_with_standard_dimensions(self):
        og_path = REPO_ROOT / "static" / "og-preview.png"
        self.assertTrue(og_path.is_file(), f"Missing social preview image: {og_path}")
        with Image.open(og_path) as img:
            self.assertEqual(img.format, "PNG")
            self.assertEqual(img.size, (1200, 630))

    def test_theme_head_emits_absolute_open_graph_and_twitter_tags(self):
        html = _render_theme_head_html(
            mode="light",
            text_scale="100",
            reduce_motion=False,
            public_origin="https://libre-library.tech",
        )
        self.assertIn('property="og:title" content="Libre-Library — Academic Digital Library"', html)
        self.assertIn('property="og:description"', html)
        self.assertIn('property="og:url" content="https://libre-library.tech/"', html)
        self.assertIn('property="og:image" content="https://libre-library.tech/static/og-preview.png', html)
        self.assertIn('property="og:image:width" content="1200"', html)
        self.assertIn('property="og:image:height" content="630"', html)
        self.assertIn('name="twitter:card" content="summary_large_image"', html)
        self.assertIn('name="twitter:image" content="https://libre-library.tech/static/og-preview.png', html)

    def test_sanitize_origin_allows_valid_hosts_and_blocks_injection(self):
        self.assertEqual(_sanitize_origin("https", "libre-library.tech"), "https://libre-library.tech")
        self.assertEqual(_sanitize_origin("http", "localhost:8080"), "http://localhost:8080")
        self.assertEqual(_sanitize_origin("https, http", "libre-library.tech, proxy"), "https://libre-library.tech")
        self.assertEqual(_sanitize_origin("javascript", "libre-library.tech"), "")
        self.assertEqual(_sanitize_origin("https", 'evil.com"><script>alert(1)</script>'), "")
        self.assertEqual(_sanitize_origin("https", ""), "")


if __name__ == "__main__":
    unittest.main()
