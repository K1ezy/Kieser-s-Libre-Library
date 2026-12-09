"""Handheld & desktop Playwright verification for Libre-Library's seamless reader navigation.

Exercises a 30-page PDF (with outline chapters) and a 6-chapter EPUB completely offline
(all external requests aborted) across 390x844 phone, 320x640 compact phone, and 1280x800 desktop.
"""

from __future__ import annotations

import functools
import http.server
import os
from pathlib import Path
import socket
import socketserver
import tempfile
import threading
import zipfile

import fitz
from playwright.sync_api import sync_playwright

REPO_ROOT = Path(__file__).resolve().parent.parent


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _create_multipage_pdf(path: Path, pages: int = 30) -> None:
    doc = fitz.open()
    for idx in range(1, pages + 1):
        page = doc.new_page(width=595, height=842)
        page.insert_text((72, 110), f"Libre-Library Chapter Page {idx}", fontsize=20)
        page.insert_text((72, 150), f"Body content for page {idx} of {pages}.", fontsize=12)
    doc.set_toc([
        [1, "Chapter 1: Foundations", 1],
        [1, "Chapter 2: Data Structures", 10],
        [1, "Chapter 3: Algorithms", 20],
        [1, "Chapter 4: Conclusion", 28],
    ])
    doc.save(str(path))
    doc.close()


def _create_multichapter_epub(path: Path, chapters: int = 6) -> None:
    manifest_items = [
        '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>'
    ]
    spine_items = []
    toc_links = []
    for i in range(1, chapters + 1):
        manifest_items.append(
            f'<item id="chap{i}" href="chap{i}.xhtml" media-type="application/xhtml+xml"/>'
        )
        spine_items.append(f'<itemref idref="chap{i}"/>')
        toc_links.append(f'<li><a href="chap{i}.xhtml">Chapter {i}: Section {i}</a></li>')

    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("mimetype", "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        zf.writestr(
            "META-INF/container.xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
            "<rootfiles>"
            '<rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>'
            "</rootfiles>"
            "</container>",
        )
        zf.writestr(
            "OEBPS/content.opf",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="uid">'
            '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
            '<dc:identifier id="uid">urn:uuid:libre-nav-epub</dc:identifier>'
            "<dc:title>Multi-Chapter Navigation Test</dc:title>"
            "<dc:language>en</dc:language>"
            "</metadata>"
            f"<manifest>{''.join(manifest_items)}</manifest>"
            f"<spine>{''.join(spine_items)}</spine>"
            "</package>",
        )
        zf.writestr(
            "OEBPS/nav.xhtml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops">'
            "<head><title>TOC</title></head>"
            f'<body><nav epub:type="toc"><ol>{"".join(toc_links)}</ol></nav></body>'
            "</html>",
        )
        for i in range(1, chapters + 1):
            body_paras = "".join(
                f"<p>Chapter {i} paragraph {p}. Seamless handheld reading navigation test content.</p>"
                for p in range(1, 12)
            )
            zf.writestr(
                f"OEBPS/chap{i}.xhtml",
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<html xmlns="http://www.w3.org/1999/xhtml">'
                f"<head><title>Chapter {i}</title></head>"
                f"<body><h1>Chapter {i}: Section {i}</h1>{body_paras}</body>"
                "</html>",
            )


class _FixtureHandler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, fixtures_dir: Path, **kwargs):
        self._fixtures_dir = fixtures_dir
        super().__init__(*args, directory=str(REPO_ROOT), **kwargs)

    def log_message(self, format, *args):
        return

    def do_GET(self):
        if self.path.startswith("/api/annotations/") or self.path.startswith("/api/progress/"):
            body = b'{"annotations": [], "preferences": {}}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path == "/fixtures/book30.pdf":
            self._serve_file(self._fixtures_dir / "book30.pdf", "application/pdf")
            return
        if self.path == "/fixtures/book6.epub":
            self._serve_file(self._fixtures_dir / "book6.epub", "application/epub+zip")
            return
        super().do_GET()

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0") or 0)
        if length:
            self.rfile.read(length)
        body = b'{"status": "ok"}'
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _serve_file(self, target: Path, mime: str) -> None:
        data = target.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def _assert_no_horizontal_overflow(page, label: str) -> None:
    metrics = page.evaluate(
        "() => ({ sw: document.documentElement.scrollWidth, iw: window.innerWidth })"
    )
    assert metrics["sw"] <= metrics["iw"] + 1, (
        f"{label}: horizontal overflow detected ({metrics['sw']} > {metrics['iw']})"
    )


def _run_suite(browser, base: str, engine_name: str) -> None:
    # 1. Handheld 390x844 Touch Viewport — PDF Navigation Flow
    ctx = browser.new_context(
        viewport={"width": 390, "height": 844},
        has_touch=True,
        is_mobile=True,
    )
    ctx.route("**/*", lambda route: route.continue_() if route.request.url.startswith(base) else route.abort())
    page = ctx.new_page()

    page.goto(
        f"{base}/static/pdf-viewer/index.html?v=2.1.0&file=/fixtures/book30.pdf&book_id=pdf-nav&page=25&total=30",
        wait_until="domcontentloaded",
    )
    page.wait_for_function("() => document.getElementById('page-info').textContent.includes('Page 25 of 30')", timeout=15000)
    # Wait for initialPage=25 restoration to settle
    page.wait_for_timeout(350)
    _assert_no_horizontal_overflow(page, f"{engine_name} PDF 390px")

    # Verify touch targets >= 44px
    sizes = page.evaluate("""() => {
        const ids = ['prev', 'next', 'page-jump-trigger'];
        return ids.map(id => {
            const r = document.getElementById(id).getBoundingClientRect();
            return { id, w: r.width, h: r.height };
        });
    }""")
    for item in sizes:
        assert item["h"] >= 43.5 and item["w"] >= 43.5, f"{engine_name} PDF touch target too small: {item}"

    # Tap page pill -> opens Jump sheet -> tap Start -> lands on Page 1 immediately
    page.locator("#page-jump-trigger").tap()
    page.locator("#jump-popover.open").wait_for(timeout=5000)
    page.wait_for_timeout(260)
    page.locator('[data-jump-action="start"]').tap()
    page.wait_for_function("() => document.getElementById('page-info').textContent.includes('Page 1 of 30')", timeout=5000)

    # Return to p. 25 pill should appear and restore Page 25
    page.locator("#jump-back-pill.visible").wait_for(timeout=5000)
    back_text = page.locator("#jump-back-btn").inner_text()
    assert "Return to p. 25" in back_text, f"Expected 'Return to p. 25', got {back_text!r}"
    page.locator("#jump-back-btn").tap()
    page.wait_for_function("() => document.getElementById('page-info').textContent.includes('Page 25 of 30')", timeout=5000)

    # Case A: Handheld tap input + type digits directly (no prefilled value collision) -> tap Go -> Page 15
    page.locator("#page-jump-trigger").tap()
    page.wait_for_timeout(260)
    page.locator("#jump-page-input").tap()
    page.keyboard.type("15")
    page.locator("#jump-go-btn").tap()
    page.wait_for_function("() => document.getElementById('page-info').textContent.includes('Page 15 of 30')", timeout=5000)

    # Case B: Simulated mobile virtual keyboard collapse between pointerdown and click on Go button -> Page 8
    page.locator("#page-jump-trigger").tap()
    page.wait_for_timeout(260)
    page.locator("#jump-page-input").tap()
    page.keyboard.type("8")
    page.set_viewport_size({"width": 390, "height": 520})
    page.wait_for_timeout(80)
    page.evaluate("""() => {
        const btn = document.getElementById('jump-go-btn');
        const inp = document.getElementById('jump-page-input');
        btn.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, cancelable: true, pointerType: 'touch' }));
        inp.blur();
    }""")
    page.set_viewport_size({"width": 390, "height": 844})
    page.wait_for_function("() => document.getElementById('page-info').textContent.includes('Page 8 of 30')", timeout=5000)

    # Case C: Out-of-range page number ('999') + mobile keyboard Enter key -> clamps cleanly to Page 30
    page.locator("#page-jump-trigger").tap()
    page.wait_for_timeout(260)
    page.locator("#jump-page-input").tap()
    page.keyboard.type("999")
    page.keyboard.press("Enter")
    page.wait_for_function("() => document.getElementById('page-info').textContent.includes('Page 30 of 30')", timeout=5000)

    # Scrubber drag/change jumps to Page 5
    page.evaluate("""() => {
        const s = document.getElementById('page-scrubber');
        s.value = '5';
        s.dispatchEvent(new Event('input', { bubbles: true }));
        s.dispatchEvent(new Event('change', { bubbles: true }));
    }""")
    page.wait_for_function("() => document.getElementById('page-info').textContent.includes('Page 5 of 30')", timeout=5000)

    # Contents bottom sheet -> tap Chapter 3 (Page 20)
    page.locator("#toc-drawer-toggle").tap()
    page.locator("#toc-drawer.open").wait_for(timeout=5000)
    page.wait_for_timeout(280)
    page.locator(".toc-item", has_text="Chapter 3: Algorithms").tap()
    page.wait_for_function("() => document.getElementById('page-info').textContent.includes('Page 20 of 30')", timeout=5000)

    # 2. Handheld 390x844 Touch Viewport — EPUB Navigation Flow
    page.goto(
        f"{base}/static/epub-viewer/index.html?v=2.1.0&file=/fixtures/book6.epub&book_id=epub-nav&page=1&total=60",
        wait_until="domcontentloaded",
    )
    page.wait_for_function("() => document.getElementById('page-info').textContent.includes('of 60')", timeout=15000)
    page.wait_for_function("""() => {
        const frame = document.querySelector('#viewer iframe');
        return frame && frame.contentDocument && frame.contentDocument.body && frame.contentDocument.body.innerText.includes('Chapter 1: Section 1');
    }""", timeout=15000)
    _assert_no_horizontal_overflow(page, f"{engine_name} EPUB 390px")

    # Jump to End -> then 1-tap Start -> Page 1 -> Return pill jumps back to End
    page.locator("#page-jump-trigger").tap()
    page.locator("#jump-popover.open").wait_for(timeout=5000)
    page.wait_for_timeout(260)
    page.locator('[data-jump-action="end"]').tap()
    page.wait_for_function("() => !document.getElementById('page-info').textContent.includes('Page 1 of')", timeout=8000)

    page.locator("#page-jump-trigger").tap()
    page.wait_for_timeout(260)
    page.locator('[data-jump-action="start"]').tap()
    page.wait_for_function("() => document.getElementById('page-info').textContent.includes('Page 1 of 60')", timeout=8000)
    page.locator("#jump-back-pill.visible").wait_for(timeout=5000)
    page.locator("#jump-back-btn").tap()
    page.wait_for_function("() => !document.getElementById('page-info').textContent.includes('Page 1 of')", timeout=8000)

    # EPUB numeric input jump with mobile virtual-keyboard open (520h) -> tap Go -> keyboard close (844h)
    # Verifies epub.js resize handler does NOT revert the user's jump back to Page 1!
    page.locator("#page-jump-trigger").tap()
    page.wait_for_timeout(260)
    page.locator("#jump-page-input").tap()
    page.keyboard.type("35")
    page.set_viewport_size({"width": 390, "height": 520})
    page.wait_for_timeout(160)
    page.locator("#jump-go-btn").tap()
    page.set_viewport_size({"width": 390, "height": 844})
    page.wait_for_timeout(900)
    page.wait_for_function("() => !document.getElementById('page-info').textContent.includes('Page 1 of') && !document.getElementById('page-info').textContent.includes('Page 60 of')", timeout=8000)

    # Contents bottom sheet -> tap Chapter 4
    page.locator("#toc-drawer-toggle").tap()
    page.locator("#toc-drawer.open").wait_for(timeout=5000)
    page.wait_for_timeout(280)
    page.locator(".toc-item", has_text="Chapter 4: Section 4").tap()
    page.wait_for_function("""() => {
        const frame = document.querySelector('#viewer iframe');
        return frame && frame.contentDocument && frame.contentDocument.body && frame.contentDocument.body.innerText.includes('Chapter 4: Section 4');
    }""", timeout=10000)

    ctx.close()

    # 3. Compact 320x640 Phone Overflow Check + Desktop 1280x800 Check
    for width, height, tag in [(320, 640, "320px"), (1280, 800, "desktop")]:
        sub_ctx = browser.new_context(viewport={"width": width, "height": height})
        sub_ctx.route("**/*", lambda route: route.continue_() if route.request.url.startswith(base) else route.abort())
        p2 = sub_ctx.new_page()
        p2.goto(f"{base}/static/pdf-viewer/index.html?v=2.1.0&file=/fixtures/book30.pdf&book_id=pdf-ov&page=1&total=30", wait_until="domcontentloaded")
        p2.wait_for_function("() => document.getElementById('page-info').textContent.includes('of 30')", timeout=15000)
        _assert_no_horizontal_overflow(p2, f"{engine_name} PDF {tag}")

        p2.goto(f"{base}/static/epub-viewer/index.html?v=2.1.0&file=/fixtures/book6.epub&book_id=epub-ov&page=1&total=60", wait_until="domcontentloaded")
        p2.wait_for_function("() => document.getElementById('page-info').textContent.includes('of 60')", timeout=15000)
        _assert_no_horizontal_overflow(p2, f"{engine_name} EPUB {tag}")
        sub_ctx.close()

    print(f"OK {engine_name}: PDF & EPUB handheld (320px, 390px) + desktop navigation checks passed.")


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        _create_multipage_pdf(tmp_path / "book30.pdf", pages=30)
        _create_multichapter_epub(tmp_path / "book6.epub", chapters=6)

        port = _free_port()
        handler = functools.partial(_FixtureHandler, fixtures_dir=tmp_path)
        httpd = socketserver.TCPServer(("127.0.0.1", port), handler)
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        base = f"http://127.0.0.1:{port}"

        try:
            with sync_playwright() as p:
                launch = {"headless": True}
                if os.environ.get("LIBRE_BROWSER_CHANNEL"):
                    launch["channel"] = os.environ["LIBRE_BROWSER_CHANNEL"]
                browser = p.chromium.launch(**launch)
                try:
                    _run_suite(browser, base, "chromium")
                finally:
                    browser.close()
        finally:
            httpd.shutdown()
            httpd.server_close()


if __name__ == "__main__":
    main()
