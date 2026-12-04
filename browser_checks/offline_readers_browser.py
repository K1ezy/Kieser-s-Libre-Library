"""Offline browser smoke test verifying PDF.js, EPUB.js, JSZip, and html5-qrcode work with all external requests blocked."""

from __future__ import annotations

import functools
import http.server
import os
import socket
import socketserver
import tempfile
import threading
import zipfile
from pathlib import Path

import fitz
from playwright.sync_api import sync_playwright

REPO_ROOT = Path(__file__).resolve().parent.parent


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _create_sample_pdf(path: Path) -> None:
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((72, 120), "Libre-Library Offline PDF Smoke Test", fontsize=20)
    page.insert_text((72, 160), "Verified without internet access on campus LAN.", fontsize=12)
    doc.save(str(path))
    doc.close()


def _create_sample_epub(path: Path) -> None:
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
            "<dc:identifier id=\"uid\">urn:uuid:libre-offline-epub</dc:identifier>"
            "<dc:title>Offline EPUB Smoke Test</dc:title>"
            "<dc:language>en</dc:language>"
            "</metadata>"
            "<manifest>"
            '<item id="chap1" href="chap1.xhtml" media-type="application/xhtml+xml"/>'
            '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>'
            "</manifest>"
            "<spine><itemref idref=\"chap1\"/></spine>"
            "</package>",
        )
        zf.writestr(
            "OEBPS/nav.xhtml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops">'
            "<head><title>TOC</title></head>"
            '<body><nav epub:type="toc"><ol><li><a href="chap1.xhtml">Chapter 1</a></li></ol></nav></body>'
            "</html>",
        )
        zf.writestr(
            "OEBPS/chap1.xhtml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<html xmlns="http://www.w3.org/1999/xhtml">'
            "<head><title>Chapter 1</title></head>"
            "<body><h1>Libre-Library Offline EPUB Smoke Test</h1>"
            "<p>This EPUB rendered completely offline on a disconnected campus LAN.</p></body>"
            "</html>",
        )


class _DualRootHandler(http.server.SimpleHTTPRequestHandler):
    """Serves /static/* from repo static/ and /fixtures/* from a temp directory, plus stub APIs."""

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
        if self.path == "/fixtures/sample.pdf":
            self._serve_file(self._fixtures_dir / "sample.pdf", "application/pdf")
            return
        if self.path == "/fixtures/sample.epub":
            self._serve_file(self._fixtures_dir / "sample.epub", "application/epub+zip")
            return
        if self.path == "/fixtures/qr_test.html":
            html = (
                b'<!DOCTYPE html><html><head>'
                b'<script src="/static/vendor/html5-qrcode/html5-qrcode.min.js"></script>'
                b"</head><body><div id='qr-reader'></div></body></html>"
            )
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(html)))
            self.end_headers()
            self.wfile.write(html)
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


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        _create_sample_pdf(tmp_path / "sample.pdf")
        _create_sample_epub(tmp_path / "sample.epub")

        port = _free_port()
        handler = functools.partial(_DualRootHandler, fixtures_dir=tmp_path)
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
                    context = browser.new_context(viewport={"width": 1280, "height": 800})
                    external_attempts: list[str] = []

                    def _block_external(route):
                        url = route.request.url
                        if url.startswith(base) or url.startswith("blob:") or url.startswith("data:"):
                            route.continue_()
                        else:
                            external_attempts.append(url)
                            route.abort("blockedbyclient")

                    context.route("**/*", _block_external)

                    # 1. Offline PDF viewer smoke test
                    pdf_page = context.new_page()
                    pdf_page.goto(
                        f"{base}/static/pdf-viewer/index.html?file=/fixtures/sample.pdf&book_id=offline-pdf",
                        wait_until="domcontentloaded",
                    )
                    pdf_page.wait_for_function(
                        "() => typeof pdfjsLib !== 'undefined' && document.getElementById('page-count-display')?.textContent.includes('1')",
                        timeout=15000,
                    )
                    pdf_page.wait_for_function(
                        "() => { const c = document.querySelector('#pdf-viewer canvas'); return c && c.width > 100 && c.height > 100; }",
                        timeout=15000,
                    )
                    pdf_page.close()

                    # 2. Offline EPUB viewer smoke test
                    epub_page = context.new_page()
                    epub_page.goto(
                        f"{base}/static/epub-viewer/index.html?file=/fixtures/sample.epub&book_id=offline-epub",
                        wait_until="domcontentloaded",
                    )
                    epub_page.wait_for_function(
                        "() => typeof JSZip !== 'undefined' && typeof ePub !== 'undefined'",
                        timeout=15000,
                    )
                    epub_page.wait_for_function(
                        "() => { const f = document.querySelector('#viewer iframe'); return f && f.contentDocument && f.contentDocument.body && f.contentDocument.body.innerText.includes('Libre-Library Offline EPUB Smoke Test'); }",
                        timeout=15000,
                    )
                    epub_page.close()

                    # 3. Offline html5-qrcode scanner bundle smoke test
                    qr_page = context.new_page()
                    qr_page.goto(f"{base}/fixtures/qr_test.html", wait_until="domcontentloaded")
                    assert qr_page.evaluate("() => typeof Html5Qrcode === 'function'")
                    qr_page.close()

                    assert not external_attempts, f"Unexpected external network attempts: {external_attempts}"
                    print("OFFLINE SMOKE TEST PASSED: PDF.js, EPUB.js, JSZip, and html5-qrcode loaded with 0 external requests.")
                finally:
                    browser.close()
        finally:
            httpd.shutdown()
            httpd.server_close()


if __name__ == "__main__":
    main()
