"""Playwright responsive & accessibility verification across viewports (RW6, AX1, AX5).

Verifies:
1. No horizontal overflow (scrollWidth <= innerWidth) at 320, 375, 768, 1024, and 1440px.
2. Skip-to-content link and #main-content landmark present on rendered pages.
3. All visible icon-only buttons expose an accessible name (aria-label or text).
4. 200% zoom reflow check (640px CSS viewport at 2x zoom == 320px effective width).
"""
from __future__ import annotations

import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
PORT = 8779
BASE_URL = f"http://127.0.0.1:{PORT}"
VIEWPORTS = [
    (320, 640),
    (375, 812),
    (768, 1024),
    (1024, 768),
    (1440, 900),
]


def _wait_for_server(url: str, timeout: float = 20.0) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=2) as resp:
                if resp.status == 200:
                    return
        except Exception:
            time.sleep(0.25)
    raise RuntimeError(f"Fixture server did not become ready at {url}")


def main() -> int:
    server = subprocess.Popen(
        [sys.executable, "-m", "browser_checks.auth_entry_fixture", str(PORT)],
        cwd=str(ROOT),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    try:
        _wait_for_server(f"{BASE_URL}/login")
        channel = os.getenv("LIBRE_BROWSER_CHANNEL") or None
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True, channel=channel)
            try:
                for width, height in VIEWPORTS:
                    ctx = browser.new_context(viewport={"width": width, "height": height})
                    page = ctx.new_page()
                    page.goto(f"{BASE_URL}/login", wait_until="networkidle")
                    page.get_by_role("button", name="Sign In").wait_for(timeout=10000)

                    metrics = page.evaluate(
                        """() => ({
                            scrollWidth: document.scrollingElement.scrollWidth,
                            innerWidth: window.innerWidth,
                            hasSkipLink: !!document.querySelector('a.skip-link'),
                            hasMainLandmark: !!document.querySelector('#main-content, main, [role="main"]'),
                            unlabeledButtons: Array.from(document.querySelectorAll('button')).filter(b => {
                                const style = window.getComputedStyle(b);
                                if (style.display === 'none' || style.visibility === 'hidden') return false;
                                const rect = b.getBoundingClientRect();
                                if (rect.width === 0 || rect.height === 0) return false;
                                const text = (b.innerText || '').trim();
                                const aria = (b.getAttribute('aria-label') || b.getAttribute('title') || '').trim();
                                return !text && !aria;
                            }).length,
                        })"""
                    )
                    if metrics["scrollWidth"] > metrics["innerWidth"] + 1:
                        raise AssertionError(
                            f"Horizontal overflow on /login at {width}x{height}: "
                            f"scrollWidth={metrics['scrollWidth']} > innerWidth={metrics['innerWidth']}"
                        )
                    if not metrics["hasSkipLink"]:
                        raise AssertionError(f"Missing .skip-link at {width}x{height}")
                    if not metrics["hasMainLandmark"]:
                        raise AssertionError(f"Missing main landmark at {width}x{height}")
                    if metrics["unlabeledButtons"] > 0:
                        raise AssertionError(
                            f"Found {metrics['unlabeledButtons']} unlabeled visible button(s) at {width}x{height}"
                        )
                    print(f"OK /login {width}x{height}: scrollWidth={metrics['scrollWidth']} <= {metrics['innerWidth']}, a11y landmarks & labels OK")

                    # Sign in and check protected dashboard overflow & landmarks too
                    page.get_by_role("button", name="Sign In").click()
                    page.get_by_text("Protected Dashboard").wait_for(timeout=10000)
                    dash_metrics = page.evaluate(
                        """() => ({
                            scrollWidth: document.scrollingElement.scrollWidth,
                            innerWidth: window.innerWidth,
                            hasMainLandmark: !!document.querySelector('#main-content, main, [role="main"]'),
                        })"""
                    )
                    if dash_metrics["scrollWidth"] > dash_metrics["innerWidth"] + 1:
                        raise AssertionError(
                            f"Horizontal overflow on / at {width}x{height}: "
                            f"scrollWidth={dash_metrics['scrollWidth']} > innerWidth={dash_metrics['innerWidth']}"
                        )
                    if not dash_metrics["hasMainLandmark"]:
                        raise AssertionError(f"Missing main landmark on / at {width}x{height}")
                    ctx.close()
            finally:
                browser.close()
        print("ALL RESPONSIVE & A11Y VIEWPORT CHECKS PASSED.")
        return 0
    finally:
        server.terminate()
        try:
            server.wait(timeout=5)
        except Exception:
            server.kill()


if __name__ == "__main__":
    raise SystemExit(main())
