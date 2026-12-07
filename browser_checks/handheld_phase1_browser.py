"""Phase 1 handheld UI/UX verification across the full viewport matrix (320px to 1440px + short landscape)."""

import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

VIEWPORT_MATRIX = [
    (320, 640),   # Compact phone
    (360, 800),   # Standard Android phone
    (390, 844),   # iPhone portrait
    (412, 915),   # Android flagship portrait
    (430, 932),   # Large phone
    (440, 956),   # Larger flagship portrait
    (600, 900),   # Narrow tablet / unfolded handheld
    (768, 1024),  # Tablet portrait
    (1024, 768),  # Tablet landscape
    (667, 375),   # Short landscape handheld (height <= 500px)
    (844, 390),   # Phone landscape
    (1440, 900),  # Desktop
]


def check_initial_control(control, *, target_size=False, enabled=True):
    """Measure before Playwright can scroll or click the control into view."""
    control.wait_for(state='visible')
    metrics = control.evaluate('''async element => {
        for (let ancestor = element; ancestor; ancestor = ancestor.parentElement) {
            const animations = ancestor.getAnimations().filter(animation =>
                animation.playState === 'running' && Number.isFinite(animation.effect.getComputedTiming().endTime)
            );
            await Promise.allSettled(animations.map(animation => animation.finished));
        }
        const {left, top, right, bottom, width, height} = element.getBoundingClientRect();
        const viewport = window.visualViewport;
        const {offsetLeft, offsetTop} = viewport;
        const hit = document.elementFromPoint(left + width / 2, top + height / 2);
        return {
            inView: left >= offsetLeft - 1 && top >= offsetTop - 1 &&
                right <= offsetLeft + viewport.width + 1 && bottom <= offsetTop + viewport.height + 1,
            exposed: hit === element || element.contains(hit),
            left, top, right, bottom, width, height,
            viewport: [viewport.width, viewport.height],
        };
    }''')
    assert metrics['inView'] and metrics['exposed'], (str(control), metrics)
    if target_size:
        assert metrics['width'] >= 43 and metrics['height'] >= 43, (str(control), metrics)
        if enabled:
            assert control.is_enabled(), (str(control), metrics)
    return metrics


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


def wait_for_server(url: str) -> None:
    for _ in range(80):
        try:
            if httpx.get(url + '/planner', timeout=0.5).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.25)
    raise RuntimeError('Fixture server did not start')


def check_viewport(browser, url: str, width: int, height: int) -> None:
    handheld = width < 640 or height <= 500
    ctx = browser.new_context(viewport={'width': width, 'height': height}, is_mobile=handheld, has_touch=handheld)
    page = ctx.new_page()
    try:
        screenshot_root = os.getenv('LIBRE_HANDHELD_SCREENSHOTS')
        theme = 'dark' if width in (440, 1440) else 'light'
        page.goto(url + '/planner')
        page.get_by_role('button', name='Sign In', exact=True).click()
        topics = page.get_by_text('Your Study Topics', exact=True)
        topics.wait_for(timeout=10000)
        if handheld:
            check_initial_control(page.get_by_test_id('planner-new-topic-btn'), target_size=True)
            quiz = check_initial_control(page.get_by_test_id('planner-open-mc-btn'), target_size=True)
            flashcards = check_initial_control(page.get_by_test_id('planner-open-fc-btn'), target_size=True)
            assert max(flashcards['left'] - quiz['right'], flashcards['top'] - quiz['bottom']) >= 7.5
            if height > 500:
                check_initial_control(topics)
        if screenshot_root and width in (390, 440, 844, 1440):
            if theme == 'dark':
                if width < 768:
                    page.get_by_test_id('header-account-btn').click()
                    page.get_by_test_id('account-menu-theme').click()
                else:
                    page.get_by_test_id('header-theme-btn').click()
                page.wait_for_function('''() => document.documentElement.dataset.theme === 'dark' &&
                    getComputedStyle(document.documentElement).backgroundColor === getComputedStyle(document.body).backgroundColor
                ''')
            directory = Path(screenshot_root)
            directory.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=directory / f'planner-{width}x{height}-{theme}.png', animations='disabled')

        metrics = page.evaluate('''() => {
            const header = document.querySelector('.libre-app-header');
            const menuBtn = document.querySelector('[data-testid="header-menu-btn"]');
            const searchBtn = document.querySelector('[data-testid="header-search-btn"]');
            const accountBtn = document.querySelector('[data-testid="header-account-btn"]');
            const themeBtn = document.querySelector('[data-testid="header-theme-btn"]');
            const notifBtn = document.querySelector('[data-testid="header-notif-btn"]');
            const desktopSearch = document.querySelector('[data-testid="desktop-header-search"]');
            const isVis = (el) => {
                if (!el) return false;
                const s = getComputedStyle(el);
                const r = el.getBoundingClientRect();
                return s.display !== 'none' && s.visibility !== 'hidden' && r.width > 0 && r.height > 0;
            };
            return {
                scrollWidth: document.documentElement.scrollWidth,
                innerWidth: window.innerWidth,
                headerHeight: header ? header.getBoundingClientRect().height : 0,
                menuVisible: isVis(menuBtn),
                menuBox: menuBtn ? menuBtn.getBoundingClientRect() : null,
                searchBtnVisible: isVis(searchBtn),
                accountVisible: isVis(accountBtn),
                accountBox: accountBtn ? accountBtn.getBoundingClientRect() : null,
                themeVisible: isVis(themeBtn),
                notifVisible: isVis(notifBtn),
                desktopSearchVisible: isVis(desktopSearch),
            };
        }''')

        assert metrics['scrollWidth'] <= width + 2, (width, height, metrics)
        assert metrics['menuVisible'] and metrics['accountVisible'], (width, height, metrics)
        assert metrics['menuBox']['width'] >= 44 and metrics['menuBox']['height'] >= 44, (width, metrics['menuBox'])
        assert metrics['accountBox']['width'] >= 44 and metrics['accountBox']['height'] >= 44, (width, metrics['accountBox'])

        assert not metrics['searchBtnVisible'], (width, height, 'Top header search button must be removed')
        assert not metrics['desktopSearchVisible'], (width, height, 'Top header searchbar must be removed')

        if width < 768:
            # Handheld: compact 56px header (or <=50px in short landscape), Theme & Notifs consolidated in Account
            max_header = 52 if height <= 500 else 60
            assert metrics['headerHeight'] <= max_header, (width, height, metrics['headerHeight'])
            assert not metrics['themeVisible'], (width, height, 'Theme toggle must be consolidated in Account <768px')
            assert not metrics['notifVisible'], (width, height, 'Notifications must be consolidated in Account <768px')
        else:
            assert metrics['themeVisible'] and metrics['notifVisible'], (width, height, metrics)

        # On 360x800 phone, verify drawer sizing + focus restoration, Account menu items, Accessibility modal, and bounded confirmation dialog
        if width == 360 and height == 800:
            # 1. No extra standalone accessibility/security icons in the top bar
            assert page.locator('[data-testid="header-account-center-btn"]').count() == 0
            assert page.locator('[data-testid="header-accessibility-btn"]').count() == 0

            # 1b. Account menu shows read-only standing quota + unique actions (no duplicate QR/ID/Security items)
            page.locator('[data-testid="header-account-btn"]').click()
            page.locator('[data-testid="account-menu-quota"]').wait_for(state='visible', timeout=3000)
            page.locator('[data-testid="account-menu-profile"]').wait_for(state='visible', timeout=3000)
            page.locator('[data-testid="account-menu-theme"]').wait_for(state='visible', timeout=3000)
            page.locator('[data-testid="account-menu-notifs"]').wait_for(state='visible', timeout=3000)
            page.locator('[data-testid="account-menu-accessibility"]').wait_for(state='visible', timeout=3000)
            assert page.locator('[data-testid="account-menu-security"]').count() == 0
            assert page.locator('[data-testid="account-menu-qr-pass"]').count() == 0
            assert page.locator('[data-testid="account-menu-inspect-id"]').count() == 0

            # 1c. Accessibility & Settings contains only unique controls (no duplicate Theme, Sign Out, or Export)
            page.locator('[data-testid="account-menu-accessibility"]').click()
            center_dlg = page.locator('[data-testid="account-center-dialog"]')
            center_dlg.wait_for(state='visible', timeout=5000)
            assert center_dlg.locator('[data-testid="a11y-dialog-shortcuts-btn"]').is_visible()
            assert center_dlg.locator('[data-testid="a11y-text-scale-toggle"]').is_visible()
            assert center_dlg.locator('[data-testid="a11y-reduce-motion-switch"]').is_visible()
            assert center_dlg.locator('[data-testid="a11y-reader-theme-select"]').is_visible()
            assert center_dlg.locator('[data-testid="account-signout-all-btn"]').is_visible()
            assert center_dlg.locator('[data-testid="a11y-dialog-theme-btn"]').count() == 0
            assert center_dlg.locator('[data-testid="account-export-history-btn"]').count() == 0
            # Progressive disclosure: Change Password starts collapsed, clicking reveals Update Password button
            center_dlg.locator('[data-testid="account-change-pwd-expansion"]').get_by_text('Change Password', exact=True).click()
            center_dlg.locator('[data-testid="account-update-password-btn"]').wait_for(state='visible', timeout=3000)
            # Reduce Motion switch updates <html data-reduce-motion="true">
            center_dlg.locator('[data-testid="a11y-reduce-motion-switch"]').click()
            page.wait_for_function("() => document.documentElement.getAttribute('data-reduce-motion') === 'true'", timeout=3000)
            center_dlg.locator('[data-testid="a11y-reduce-motion-switch"]').click()
            center_dlg.get_by_role('button', name='Close Accessibility dialog').click()
            center_dlg.wait_for(state='hidden', timeout=5000)

            # 2. Short dialog stays bounded & centered (not 100dvh full-screen!)
            page.locator('[data-testid="planner-new-topic-btn"]').click()
            page.get_by_text('New Study Topic').wait_for(timeout=5000)
            dlg_box = page.locator('.libre-dialog-confirm').bounding_box()
            assert dlg_box and dlg_box['height'] < 600, dlg_box
            page.get_by_role('button', name='Cancel', exact=True).click()

            # 3. Open Multiple Choice Q&A -> verify drawer highlights Study Planner, has NO bottom profile link, & restores focus
            page.locator('[data-testid="planner-open-mc-btn"]').click()
            page.wait_for_url('**/planner/multiple-choice', timeout=8000)
            page.get_by_role('heading', name='Multiple Choice Q&A').wait_for(timeout=5000)
            assert page.evaluate('document.documentElement.scrollWidth') <= width + 2

            page.locator('[data-testid="header-menu-btn"]').click()
            drawer = page.locator('[data-testid="nav-drawer"]')
            drawer.wait_for(state='visible', timeout=5000)
            drawer_box = drawer.bounding_box()
            assert drawer_box and drawer_box['width'] <= min(322, width * 0.89), drawer_box
            assert drawer.locator('[data-libre-nav="/planner"][aria-current="page"]').count() == 1
            assert drawer.locator('[data-libre-nav="/profile"]').count() == 0, 'Bottom sidebar user profile link must be removed'
            page.get_by_role('button', name='Close navigation sidebar').click()
            page.wait_for_function(
                "() => document.activeElement && document.activeElement.id === 'libre-menu-trigger'",
                timeout=5000,
            )

        if width in (390, 412, 440):
            for route, options in (('multiple-choice', 'Question options'), ('flashcards', 'Flashcard options')):
                page.goto(f'{url}/planner/{route}')
                check_initial_control(page.get_by_test_id('study-library-select'))
                check_initial_control(page.get_by_test_id('study-primary-generate-btn'), target_size=True, enabled=False)
                expect_collapsed = page.get_by_test_id('study-count-options').get_by_role('button', name=f'Expand "{options}"')
                assert expect_collapsed.get_attribute('aria-expanded') == 'false', options
            page.goto(f'{url}/summarizer')
            check_initial_control(page.get_by_test_id('summarizer-generate-btn'), target_size=True)

        print(f'OK {width}x{height}: header={metrics["headerHeight"]:.0f}px scrollWidth={metrics["scrollWidth"]}/{width}')
    finally:
        ctx.close()


def main() -> None:
    port = free_port()
    url = f'http://127.0.0.1:{port}'
    server = subprocess.Popen(
        [sys.executable, '-m', 'browser_checks.practice_quiz_fixture', str(port)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        wait_for_server(url)
        with sync_playwright() as pw:
            launch = {'headless': True}
            if os.environ.get('LIBRE_BROWSER_CHANNEL'):
                launch['channel'] = os.environ['LIBRE_BROWSER_CHANNEL']
            browser = pw.chromium.launch(**launch)
            try:
                for w, h in VIEWPORT_MATRIX:
                    check_viewport(browser, url, w, h)
            finally:
                browser.close()
    finally:
        server.terminate()
        try:
            server.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            server.kill()
            server.communicate()


if __name__ == '__main__':
    main()
