"""Verify production first-screen layouts, interactions, and visual reflow."""

import os
import subprocess
import sys
import time
from pathlib import Path

import httpx
from playwright.sync_api import expect, sync_playwright

from browser_checks.handheld_phase1_browser import check_initial_control, free_port

PORTRAITS = ((390, 844), (412, 915), (440, 956))


def open_page(page, url, route):
    response = page.goto(url + route)
    assert response and response.ok, (route, response.status if response else None)
    page.evaluate('document.fonts.ready')
    page.wait_for_function('''() => !document.getAnimations().some(
        animation => animation.animationName === 'libre-page-enter' && animation.playState === 'running'
    )''')
    assert page.evaluate('document.scrollingElement.scrollWidth <= innerWidth + 1'), route


def start_session(page, url, role='student', theme='light', scale='100'):
    open_page(page, url, f'/fixture-session?role={role}&theme={theme}&scale={scale}')


def screenshot(page, name):
    output = os.getenv('LIBRE_HANDHELD_SCREENSHOTS')
    if output:
        directory = Path(output)
        directory.mkdir(parents=True, exist_ok=True)
        width, height = page.viewport_size.values()
        theme = page.locator('html').get_attribute('data-theme') or 'light'
        page.screenshot(path=directory / f'{name}-{width}x{height}-{theme}.png', animations='disabled')


def check_catalog(page, url, interact):
    open_page(page, url, '/books')
    check_initial_control(page.get_by_label('Search catalog', exact=True))
    filters = page.get_by_test_id('catalog-filters').locator('.q-expansion-item__container > .q-item')
    check_initial_control(filters, target_size=True)
    check_initial_control(page.get_by_test_id('catalog-tab-completed'), target_size=True)
    check_initial_control(page.locator('.book-card-item .q-img').first)
    if interact:
        expect(filters).to_have_attribute('aria-expanded', 'false')
        filters.click()
        page.get_by_test_id('catalog-filters').locator('.q-select').first.click()
        page.get_by_role('option', name='PDF', exact=True).click()
        expect(page.get_by_text('No books match your filters', exact=True)).to_be_visible()
        screenshot(page, 'catalog-filters')
        filters.click()
        expect(page.get_by_role('status').filter(has_text='PDF')).to_be_visible()
        check_initial_control(page.get_by_role('button', name='Reset Filters', exact=True), target_size=True)
        page.get_by_role('button', name='Reset Filters', exact=True).click()
        expect(page.get_by_role('status').filter(has_text='PDF')).to_have_count(0)


def check_chat(page, url, interact):
    open_page(page, url, '/chat')
    history = page.get_by_role('button', name='Conversation history', exact=True)
    new_chat = page.get_by_role('button', name='Start New Chat Session', exact=True)
    send = page.get_by_role('button', name='Send message', exact=True)
    prompt = page.get_by_placeholder('Ask TARS anything...')
    for control in (history, new_chat, send):
        check_initial_control(control, target_size=True)
    check_initial_control(prompt)
    if interact:
        prompt.fill('Can you summarize the field notes?')
        options = page.get_by_role('button', name='Chat Options', exact=True)
        for attempt in range(2):
            options.click()
            expect(page.get_by_text('Export chat (Markdown)', exact=True)).to_be_visible()
            if attempt == 0:
                screenshot(page, 'chat-options')
            page.mouse.click(page.viewport_size['width'] / 2, 24)
            expect(page.get_by_text('Export chat (Markdown)', exact=True)).to_be_hidden()
            expect(prompt).to_have_value('Can you summarize the field notes?')
            check_initial_control(send, target_size=True)
        screenshot(page, 'chat-composer')


def check_student(page, url, interact):
    open_page(page, url, '/')
    for label in ('TARS AI Librarian', 'Study Planner', 'Library Pass', 'Catalog'):
        check_initial_control(page.get_by_role('link', name=label, exact=True), target_size=True)
    check_initial_control(page.get_by_role('button', name='Resume Reading', exact=True), target_size=True)
    screenshot(page, 'home')
    check_catalog(page, url, interact)
    open_page(page, url, '/book/fixture-book')
    check_initial_control(page.get_by_role('heading', name='Field Notes on Library Collections and Institutional Research'))
    check_initial_control(page.get_by_role('button', name='Read Now', exact=True), target_size=True)
    open_page(page, url, '/read/fixture-book')
    check_initial_control(page.get_by_role('button', name='Back to Library', exact=True), target_size=True)
    check_initial_control(page.get_by_role('button', name='Reader options', exact=True), target_size=True)
    expect(page.get_by_text('Field notes from the library.', exact=True).first).to_be_visible()
    screenshot(page, 'reader')
    check_chat(page, url, interact)
    open_page(page, url, '/attendance')
    purpose = page.get_by_test_id('pass-purpose')
    check_initial_control(page.locator('.q-field__control').filter(has=purpose), target_size=True)
    qr = page.get_by_test_id('attendance-qr')
    assert check_initial_control(qr)['width'] >= 140
    if interact:
        qr_image = qr.locator('.q-img__image--loaded').last
        src = qr_image.get_attribute('src')
        purpose.click()
        page.get_by_role('option', name='Research / Thesis', exact=True).click()
        page.wait_for_function('''previous => {
            const images = document.querySelectorAll('[data-testid="attendance-qr"] .q-img__image--loaded');
            return images.length > 0 && images[images.length - 1].getAttribute('src') !== previous;
        }''', arg=src)
        screenshot(page, 'library-pass')
    open_page(page, url, '/requisitions')
    request_button = page.get_by_test_id('new-book-request-btn')
    check_initial_control(request_button, target_size=True)
    if interact:
        request_button.focus()
        request_button.press('Enter')
        request_dialog = page.get_by_test_id('book-request-dialog')
        title = request_dialog.get_by_label('Book / Resource Title *', exact=True)
        title.fill('Field Notes on Archival Collections')
        close = request_dialog.get_by_role('button', name='Close request dialog', exact=True)
        check_initial_control(close, target_size=True)
        screenshot(page, 'book-request')
        close.click()
        expect(request_dialog).to_be_hidden()
        expect(request_button).to_be_focused()


def check_operations(page, url, theme):
    start_session(page, url, 'faculty', theme)
    open_page(page, url, '/requisitions')
    check_initial_control(page.get_by_test_id('new-book-request-btn'), target_size=True)
    open_page(page, url, '/analytics')
    check_initial_control(page.get_by_role('button', name='30 Days', exact=True), target_size=True)
    check_initial_control(page.get_by_text('Curriculum Requisitions', exact=True).first)
    start_session(page, url, 'librarian', theme)
    open_page(page, url, '/attendance')
    check_initial_control(page.get_by_role('button', name='Activate camera scanner', exact=True), target_size=True)
    check_initial_control(page.get_by_role('button', name='Record Scan', exact=True), target_size=True)
    open_page(page, url, '/librarian')
    check_initial_control(page.get_by_role('link', name='Ingest & Catalog Book', exact=False), target_size=True)
    open_page(page, url, '/requisitions')
    check_initial_control(page.get_by_role('link', name='Review pending requests', exact=True), target_size=True)
    open_page(page, url, '/upload')
    check_initial_control(page.get_by_text('Choose files', exact=True))
    start_session(page, url, 'admin', theme)
    open_page(page, url, '/admin')
    check_initial_control(page.get_by_role('link', name='Manage accounts', exact=True), target_size=True)
    check_initial_control(page.get_by_role('link', name='Catalog indexing', exact=True), target_size=True)


def check_auth(page, url, interact):
    open_page(page, url, '/login')
    check_initial_control(page.get_by_role('button', name='Sign In', exact=True), target_size=True)
    open_page(page, url, '/signup')
    next_step = page.get_by_role('button', name='Continue to Program Details', exact=True)
    check_initial_control(next_step, target_size=True)
    if interact:
        page.get_by_label('Full Legal Name *', exact=True).fill('Fixture Student')
        next_step.click()
        expect(page.get_by_label('Full Legal Name *', exact=True)).to_have_value('Fixture Student')
        expect(page.get_by_text('Institutional ID is required.', exact=True)).to_be_visible()
        screenshot(page, 'signup-validation')
        for label, value in (
            ('Registered Institutional ID *', '23-00125'),
            ('Username *', 'fixturestudent'),
            ('Institutional Email Address *', 'fixturestudent@example.com'),
            ('Password (min 8 characters) *', 'Sample-only-passphrase-84'),
            ('Confirm Password *', 'Sample-only-passphrase-84'),
        ):
            page.get_by_label(label, exact=True).fill(value)
        next_step.click()
        check_initial_control(page.get_by_role('button', name='Create Account', exact=True), target_size=True)
        page.get_by_role('button', name='Back', exact=True).click()
        expect(page.get_by_label('Full Legal Name *', exact=True)).to_have_value('Fixture Student')


def check_browser(browser, url):
    for width, height in PORTRAITS:
        theme = 'dark' if width == 440 else 'light'
        context = browser.new_context(viewport={'width': width, 'height': height}, has_touch=True, is_mobile=True)
        try:
            page = context.new_page()
            page.set_default_timeout(7000)
            check_auth(page, url, interact=width == 390)
            start_session(page, url, theme=theme)
            check_student(page, url, interact=width == 390)
            check_operations(page, url, theme)
            print(f'OK {browser.browser_type.name} {width}x{height} {theme}', flush=True)
        finally:
            context.close()

    for width, height, mobile in ((320, 640, True), (844, 390, True), (768, 1024, False), (1440, 900, False)):
        context = browser.new_context(
            viewport={'width': width, 'height': height}, has_touch=mobile, is_mobile=mobile, reduced_motion='reduce',
        )
        try:
            page = context.new_page()
            page.set_default_timeout(7000)
            start_session(page, url, theme='dark', scale='120' if width == 320 else '100')
            check_chat(page, url, interact=width == 844)
            if width == 844:
                page.get_by_placeholder('Ask TARS anything...').focus()
                page.set_viewport_size({'width': width, 'height': 320})
                check_initial_control(page.get_by_role('button', name='Send message', exact=True), target_size=True)
            print(f'OK {browser.browser_type.name} {width}x{height} reduced motion', flush=True)
        finally:
            context.close()


def main():
    port = free_port()
    url = f'http://127.0.0.1:{port}'
    server = subprocess.Popen([sys.executable, '-m', 'browser_checks.handheld_pages_fixture', str(port)])
    try:
        for _ in range(200):
            if server.poll() is not None:
                raise RuntimeError('Handheld pages fixture exited')
            try:
                if httpx.get(url + '/fixture-session', timeout=0.5).is_success:
                    break
            except httpx.HTTPError:
                pass
            time.sleep(0.1)
        else:
            raise RuntimeError('Handheld pages fixture did not start')
        with sync_playwright() as playwright:
            for name in sys.argv[1:] or ('chromium', 'webkit'):
                options = {}
                if name == 'chromium' and os.getenv('LIBRE_BROWSER_CHANNEL'):
                    options['channel'] = os.environ['LIBRE_BROWSER_CHANNEL']
                with getattr(playwright, name).launch(**options) as browser:
                    check_browser(browser, url)
    finally:
        server.terminate()
        server.wait(timeout=10)


if __name__ == '__main__':
    main()
