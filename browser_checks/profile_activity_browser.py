"""Check the real profile heatmap layout and refresh behavior in Chromium."""

import os
from io import BytesIO
import socket
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone

import httpx
from playwright.sync_api import sync_playwright
from PIL import Image

from browser_checks.handheld_phase1_browser import check_initial_control


def check_mobile_photo_uploads(page):
    upload = BytesIO()
    Image.frombytes('RGB', (2500, 2500), os.urandom(2500 * 2500 * 3)).save(upload, 'PNG')
    limit = 20 * 1024 * 1024
    assert 18_000_000 < len(upload.getvalue()) < limit
    photo = upload.getvalue().ljust(limit, b'\0')
    cover = page.get_by_test_id('profile-cover-frame').bounding_box()
    avatar = page.get_by_test_id('profile-avatar-frame').bounding_box()
    assert cover['height'] >= 128 and avatar['y'] > cover['y'] + cover['height'], (cover, avatar)

    # 1. Early release (~150ms) and drag (>15px) on cover must NOT reveal settings gear
    cover_btn = page.get_by_test_id('profile-cover-photo')
    cover_settings = page.get_by_test_id('profile-cover-settings')
    assert not cover_settings.is_visible()
    cbox = cover_btn.bounding_box()
    page.mouse.move(cbox['x'] + cbox['width'] / 2, cbox['y'] + cbox['height'] / 2)
    page.mouse.down()
    page.wait_for_timeout(150)
    page.mouse.move(cbox['x'] + cbox['width'] / 2, cbox['y'] + cbox['height'] / 2 + 24)
    page.wait_for_timeout(420)
    page.mouse.up()
    assert not cover_settings.is_visible(), 'Drag/scroll should cancel long-press hold'

    # 2. Quick tap on cover opens image-only preview (NOT settings), and repeated open/close works cleanly
    for _ in range(2):
        cover_btn.tap()
        preview = page.locator('.q-dialog img.object-contain')
        preview.wait_for()
        assert not cover_settings.is_visible()
        pbox = preview.bounding_box()
        vp = page.viewport_size
        assert pbox and pbox['width'] <= vp['width'] and pbox['height'] <= vp['height'], (pbox, vp)
        preview.tap()
        preview.wait_for(state='hidden')

    # 3. Keyboard Shift+F10 reveals settings gear without opening preview
    cover_btn.focus()
    page.keyboard.press('Shift+F10')
    cover_settings.wait_for()
    assert not page.locator('.q-dialog img.object-contain').is_visible()
    # Quick tap hides settings and opens preview cleanly
    cover_btn.tap()
    preview = page.locator('.q-dialog img.object-contain')
    preview.wait_for()
    assert not cover_settings.is_visible()
    preview.tap()
    preview.wait_for(state='hidden')

    # 4. Deliberate ~500ms hold reveals each photo's settings gear, blocks preview, supports 20 MiB upload & Adjust
    for kind, saved, selector in (
        ('avatar', 'Profile photo aligned & saved successfully!', 'avatars'),
        ('cover', 'Cover banner aligned & saved successfully!', 'covers'),
    ):
        photo_button = page.get_by_test_id(f'profile-{kind}-photo')
        settings = page.get_by_test_id(f'profile-{kind}-settings')
        assert not settings.is_visible()
        photo_button.click(delay=620)
        settings.wait_for()
        assert not page.locator('.q-dialog img.object-contain').is_visible()
        settings.click()
        page.get_by_text('Change photo', exact=True).click()
        input_field = page.locator('.libre-dropzone input[type=file]')
        input_field.set_input_files({'name': 'too-large.png', 'mimeType': 'image/png', 'buffer': photo + b'\0'})
        page.locator('.q-notification').filter(has_text='up to 20 MB').wait_for()
        with page.expect_file_chooser() as chooser:
            input_field.click()
        chooser.value.set_files({'name': 'phone-photo.png', 'mimeType': 'image/png', 'buffer': photo})
        page.locator('.cropper-container').wait_for()
        page.get_by_role('button', name='Confirm & Save', exact=True).click()
        page.get_by_text(saved, exact=True).wait_for()
        page.reload()
        expected = page.locator(f'img[src*="/static/uploads/{selector}/"]').first
        expected.wait_for()
        page.wait_for_function('(fragment) => [...document.images].some(img => img.src.includes(fragment) && img.naturalWidth > 0)',
                               arg=f'/static/uploads/{selector}/')
        # After upload, settings menu offers both Change photo and Adjust photo
        photo_button = page.get_by_test_id(f'profile-{kind}-photo')
        settings = page.get_by_test_id(f'profile-{kind}-settings')
        photo_button.click(delay=620)
        settings.wait_for()
        settings.click()
        page.get_by_text('Change photo', exact=True).wait_for()
        page.get_by_text('Adjust photo', exact=True).wait_for()
        page.keyboard.press('Escape')


def check_visitor_photos(page, url):
    # Signed-in visitor sees only member name and photos (no private details or editing controls)
    page.goto(f'{url}/profile/fixture-visitor')
    page.get_by_role('heading', name='Visitor Preview With A Long Academic Name').wait_for()
    assert not page.get_by_text('private@example.com').count()
    assert not page.get_by_text('MY BORROWED BOOKS').count()
    assert not page.get_by_test_id('inspect-id-btn').count()
    assert not page.get_by_test_id('profile-attendance-pass').count()
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1')
    v_cover = page.get_by_test_id('profile-cover-frame').bounding_box()
    v_avatar = page.get_by_test_id('profile-avatar-frame').bounding_box()
    assert v_cover['height'] >= 128 and v_avatar['y'] > v_cover['y'] + v_cover['height'], (v_cover, v_avatar)

    for kind in ('avatar', 'cover'):
        photo = page.get_by_test_id(f'profile-{kind}-photo')
        photo.tap()
        preview = page.locator('.q-dialog img.object-contain')
        preview.wait_for()
        pbox = preview.bounding_box()
        vp = page.viewport_size
        assert pbox and pbox['width'] <= vp['width'] and pbox['height'] <= vp['height'], (pbox, vp)
        # Dismiss by tapping the image itself
        preview.tap()
        preview.wait_for(state='hidden')
        # Hold on visitor photo opens preview and never reveals editing controls
        photo.click(delay=620)
        preview.wait_for()
        assert not page.get_by_test_id(f'profile-{kind}-settings').count()
        # Dismiss by tapping backdrop outside the image
        page.mouse.click(6, 6)
        preview.wait_for(state='hidden')

    # Unknown profile renders graceful unavailable state
    page.goto(f'{url}/profile/unknown-member-999')
    page.get_by_test_id('visitor-profile-unavailable').wait_for()
    assert page.get_by_role('heading', name='Profile unavailable').is_visible()

    # Home Continue Reading book-cover lightbox entry point (tap image + tap backdrop)
    page.goto(f'{url}/book-cover-lightbox-check')
    page.get_by_test_id('home-cover-trigger').tap()
    book_preview = page.locator('.q-dialog img.object-contain')
    book_preview.wait_for()
    book_preview.tap()
    book_preview.wait_for(state='hidden')
    page.get_by_test_id('home-cover-trigger').tap()
    book_preview.wait_for()
    page.mouse.click(6, 6)
    book_preview.wait_for(state='hidden')


def free_port():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


def wait_for_server(url):
    for _ in range(80):
        try:
            if httpx.get(url + '/profile', timeout=0.5).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.25)
    raise RuntimeError('Profile activity fixture did not start')


def grid_metrics(page):
    return page.locator('[data-testid="profile-activity-grid"]').evaluate('''grid => {
        const box = grid.getBoundingClientRect();
        const months = [...grid.querySelectorAll('*')].filter(el =>
            el.textContent.trim() === 'Jan' || el.textContent.trim() === 'Feb');
        return {
            columns: getComputedStyle(grid).gridTemplateColumns.split(/\\s+/).length,
            height: box.height,
            monthPositions: months.filter(el => el.children.length === 0).map(el => ({
                text: el.textContent.trim(), x: el.getBoundingClientRect().x,
                y: el.getBoundingClientRect().y,
            })),
            scrollerWidth: grid.parentElement.clientWidth,
            scrollerContentWidth: grid.parentElement.scrollWidth,
            hasActiveColor: [...grid.querySelectorAll('.hm-cell')].some(cell =>
                getComputedStyle(cell).backgroundColor === 'rgb(52, 211, 153)' ||
                getComputedStyle(cell).backgroundColor === 'rgb(167, 243, 208)'),
        };
    }''')


def check_layout(page, url):
    page.goto(url + '/profile')
    page.get_by_role('button', name='Sign In', exact=True).click()
    page.get_by_text('Fixture Reader', exact=True).first.wait_for()
    page.wait_for_function('''() => {
        const grid = document.querySelector('[data-testid="profile-activity-grid"]');
        return grid && grid.isConnected && grid.getBoundingClientRect().height > 0 &&
            getComputedStyle(grid).gridTemplateColumns.split(/\\s+/).length >= 54;
    }''', timeout=5000)
    metrics = grid_metrics(page)
    assert metrics['columns'] in (54, 55), metrics
    assert metrics['height'] < 220, metrics
    assert metrics['hasActiveColor'], metrics
    positions = {item['text']: item for item in metrics['monthPositions']}
    assert positions['Feb']['x'] > positions['Jan']['x'], metrics
    assert abs(positions['Feb']['y'] - positions['Jan']['y']) < 2, metrics
    assert page.get_by_text('MY BORROWED BOOKS').is_visible()
    assert page.get_by_text('BIOGRAPHY & RESEARCH INTERESTS').is_visible()
    return metrics


def check_role_overview(page, url, role, links, details):
    page.goto(f'{url}/profile?fixture_role={role}')
    page.get_by_role('button', name='Sign In', exact=True).click()
    overview = page.get_by_role('region', name='My Library')
    overview.wait_for()
    assert overview.get_by_role('heading', name='My Library').is_visible()
    assert page.get_by_role('link', name='Show Attendance Pass').get_attribute('href') == '/attendance?view=pass'
    assert overview.get_by_role('link').count() == len(links) + 1
    for label, href in links.items():
        assert overview.get_by_role('link', name=label, exact=True).get_attribute('href') == href
    for detail in details:
        assert overview.get_by_text(detail, exact=True).is_visible()
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1')
    loans_link = overview.get_by_role('link', name='View my loans')
    loans_link.focus()
    page.keyboard.press('Enter')
    page.wait_for_function("""() => location.hash === '#my-loans' &&
        document.getElementById('my-loans')?.getBoundingClientRect().top < innerHeight""")


def check_visual_regressions(desktop):
    legend = desktop.locator('[data-testid="profile-activity-legend"]').evaluate('''el => {
        const swatches = [...el.querySelectorAll('.hm-legend-swatch')].map(s => {
            const r = s.getBoundingClientRect();
            return { w: Math.round(r.width), h: Math.round(r.height), tipX: s.getAttribute('data-tip-x') };
        });
        return { height: Math.round(el.getBoundingClientRect().height), swatches };
    }''')
    assert legend['height'] <= 36, legend
    assert len(legend['swatches']) == 5, legend
    assert all(s['w'] == 12 and s['h'] == 12 and s['tipX'] == 'right' for s in legend['swatches']), legend

    desktop_metrics = grid_metrics(desktop)
    assert desktop_metrics['scrollerContentWidth'] <= desktop_metrics['scrollerWidth'] + 1, desktop_metrics

    tip_attrs = desktop.locator('[data-testid="profile-activity-grid"]').evaluate('''grid => ({
        leftCount: grid.querySelectorAll('.hm-cell[data-tip-x="left"]').length,
        rightCount: grid.querySelectorAll('.hm-cell[data-tip-x="right"]').length,
        bottomCount: grid.querySelectorAll('.hm-cell[data-tip-y="bottom"]').length,
    })''')
    assert tip_attrs['leftCount'] > 0 and tip_attrs['rightCount'] > 0 and tip_attrs['bottomCount'] > 0, tip_attrs

    dark_bg = desktop.evaluate('''() => {
        document.documentElement.setAttribute('data-theme', 'dark');
        const empty = document.querySelector('[data-testid="profile-activity-grid"] .hm-lvl-0');
        const bg = empty ? getComputedStyle(empty).backgroundColor : null;
        document.documentElement.removeAttribute('data-theme');
        return bg;
    }''')
    assert dark_bg == 'rgb(30, 41, 59)', dark_bg

    # Inspect ID button below Attendance Pass opens compact 3D flip modal and genuinely rotates Front <-> Back
    inspect_btn = desktop.locator('[data-testid="inspect-id-btn"]')
    assert inspect_btn.is_visible()
    inspect_btn.click()
    modal = desktop.locator('[data-testid="physical-id-modal"]')
    modal.wait_for(state='visible', timeout=5000)
    scene_box = desktop.locator('[data-testid="physical-id-scene"]').bounding_box()
    assert scene_box and 300 <= scene_box['width'] <= 490 and 180 <= scene_box['height'] <= 320, scene_box
    card = desktop.locator('[data-testid="physical-id-flip-card"]')
    scene = desktop.locator('[data-testid="physical-id-scene"]')
    assert card.evaluate("el => getComputedStyle(el).transformStyle") == 'preserve-3d'
    assert not card.evaluate("el => el.classList.contains('is-flipped')")
    # Click 1: 0deg -> 180deg (clockwise to Back)
    card.click()
    assert card.evaluate("el => el.classList.contains('is-flipped')")
    assert scene.evaluate("el => el.style.getPropertyValue('--flip-y').trim()") == '180deg'
    desktop.wait_for_timeout(150)
    mid1_m31 = card.evaluate("""el => {
        const m = getComputedStyle(el).transform.match(/matrix3d\\(([^)]+)\\)/);
        return m ? parseFloat(m[1].split(',')[8]) : 0;
    }""")
    desktop.wait_for_timeout(600)
    # Click 2: 180deg -> 360deg (continues clockwise full 360° back to Front instead of reversing)
    card.click()
    assert not card.evaluate("el => el.classList.contains('is-flipped')")
    assert scene.evaluate("el => el.style.getPropertyValue('--flip-y').trim()") == '360deg'
    desktop.wait_for_timeout(150)
    mid2_m31 = card.evaluate("""el => {
        const m = getComputedStyle(el).transform.match(/matrix3d\\(([^)]+)\\)/);
        return m ? parseFloat(m[1].split(',')[8]) : 0;
    }""")
    # Mid-turn 1 (~90deg -> sin > 0) and mid-turn 2 (~270deg -> sin < 0) prove continuous clockwise 360° motion
    assert mid1_m31 != 0 and mid2_m31 != 0 and (mid1_m31 * mid2_m31) < 0, (mid1_m31, mid2_m31)
    desktop.keyboard.press('Escape')
    modal.wait_for(state='hidden', timeout=5000)


def main():
    port = free_port()
    url = f'http://127.0.0.1:{port}'
    server = subprocess.Popen(
        [sys.executable, '-m', 'browser_checks.profile_activity_fixture', str(port)],
        stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
    )
    try:
        wait_for_server(url)
        with sync_playwright() as playwright:
            engine = (os.environ.get('LIBRE_BROWSER_ENGINE') or 'chromium').strip().lower()
            launch = {'headless': True}
            if engine == 'webkit':
                browser = playwright.webkit.launch(**launch)
            else:
                if os.environ.get('LIBRE_BROWSER_CHANNEL'):
                    launch['channel'] = os.environ['LIBRE_BROWSER_CHANNEL']
                browser = playwright.chromium.launch(**launch)
            try:
                # 0. Anonymous visitor must hit sign-in gate on /profile/{user_id}
                anon = browser.new_page(viewport={'width': 390, 'height': 844}, is_mobile=True, has_touch=True)
                anon.goto(f'{url}/profile/fixture-visitor')
                anon.wait_for_url('**/login**', timeout=5000)
                anon.get_by_role('button', name='Sign In', exact=True).wait_for()
                anon.close()
                desktop = browser.new_page(viewport={'width': 1920, 'height': 1080})
                check_layout(desktop, url)
                check_visual_regressions(desktop)
                year = datetime.now(timezone(timedelta(hours=8))).year
                desktop.get_by_role('button', name=str(year - 1), exact=True).click()
                desktop.get_by_text(f'0 unique pages viewed in {year - 1}').wait_for()
                assert grid_metrics(desktop)['columns'] in (54, 55)
                desktop.get_by_role('button', name=str(year), exact=True).click()
                desktop.get_by_text(f'2 unique pages viewed in {year}').wait_for()
                desktop.get_by_role('button', name='EDIT PROFILE').click()
                desktop.get_by_role('button', name='Cancel').click()
                desktop.get_by_role('button', name='EDIT PROFILE').wait_for()
                assert grid_metrics(desktop)['height'] < 220
                assert grid_metrics(desktop)['hasActiveColor']
                assert desktop.evaluate("[...document.querySelectorAll('style')].filter(s => s.textContent.includes('.libre-heatmap-grid')).length") == 1
                desktop.get_by_role('button', name='Account settings').click()
                desktop.get_by_test_id('account-center-dialog').wait_for(timeout=5000)
                desktop.close()

                mobile = browser.new_page(viewport={'width': 390, 'height': 844}, is_mobile=True, has_touch=True)
                mobile_metrics = check_layout(mobile, url)
                assert mobile_metrics['scrollerContentWidth'] > mobile_metrics['scrollerWidth'], mobile_metrics
                assert mobile.evaluate('document.documentElement.scrollWidth') <= 391
                check_initial_control(mobile.get_by_role('link', name='Show Attendance Pass'), target_size=True)
                check_initial_control(mobile.get_by_role('region', name='My Library').get_by_role('link').first, target_size=True)
                # Verify smooth compositor-thread 360° clockwise flip & Flip Card button + reduced-motion
                mobile.locator('[data-testid="inspect-id-btn"]').click()
                m_modal = mobile.locator('[data-testid="physical-id-modal"]')
                m_modal.wait_for(state='visible', timeout=5000)
                m_card = mobile.locator('[data-testid="physical-id-flip-card"]')
                m_scene = mobile.locator('[data-testid="physical-id-scene"]')
                assert m_card.evaluate("el => getComputedStyle(el).willChange") == 'transform'
                assert m_card.evaluate("el => getComputedStyle(el).touchAction") == 'manipulation'
                assert m_modal.evaluate("el => getComputedStyle(el.querySelector('.libre-id-glare')).display") == 'none'
                before_press = m_card.evaluate('el => getComputedStyle(el).transform')
                press_box = m_card.bounding_box()
                mobile.mouse.move(press_box['x'] + press_box['width'] / 2, press_box['y'] + press_box['height'] / 2)
                mobile.mouse.down()
                assert m_card.evaluate('el => getComputedStyle(el).transform') == before_press
                mobile.mouse.up()
                assert m_scene.evaluate("el => el.style.getPropertyValue('--flip-y').trim()") == '180deg'
                mobile.wait_for_timeout(180)
                m_mid1 = m_card.evaluate("""el => {
                    const m = getComputedStyle(el).transform.match(/matrix3d\\(([^)]+)\\)/);
                    return m ? parseFloat(m[1].split(',')[8]) : 0;
                }""")
                mobile.wait_for_timeout(560)
                m_card.tap()
                assert m_scene.evaluate("el => el.style.getPropertyValue('--flip-y').trim()") == '360deg'
                mobile.wait_for_timeout(180)
                m_mid2 = m_card.evaluate("""el => {
                    const m = getComputedStyle(el).transform.match(/matrix3d\\(([^)]+)\\)/);
                    return m ? parseFloat(m[1].split(',')[8]) : 0;
                }""")
                assert m_mid1 != 0 and m_mid2 != 0 and (m_mid1 * m_mid2) < 0, (m_mid1, m_mid2)
                mobile.wait_for_function(
                    "() => !document.querySelector('[data-testid=\"physical-id-flip-card\"]').classList.contains('is-flipping')",
                    timeout=3000,
                )
                # Flip Card button works cleanly (wait for NiceGUI round-trip + class toggle)
                mobile.get_by_test_id('physical-id-flip-btn').tap()
                mobile.wait_for_function(
                    "() => document.querySelector('[data-testid=\"physical-id-flip-card\"]').classList.contains('is-flipped')",
                    timeout=4000,
                )
                mobile.wait_for_function(
                    "() => !document.querySelector('[data-testid=\"physical-id-flip-card\"]').classList.contains('is-flipping')",
                    timeout=3000,
                )
                # Reduced-motion toggles is-flipped cleanly without 3D rotation
                mobile.evaluate("document.documentElement.setAttribute('data-reduce-motion', 'true')")
                mobile.get_by_test_id('physical-id-flip-btn').tap()
                mobile.wait_for_function(
                    "() => !document.querySelector('[data-testid=\"physical-id-flip-card\"]').classList.contains('is-flipped')",
                    timeout=4000,
                )
                mobile.evaluate("document.documentElement.setAttribute('data-reduce-motion', 'false')")
                mobile.close()

                # Spot-check narrow 320px and wide 440px phone layouts for cover height & avatar clearance
                for spot_w in (320, 440):
                    sp = browser.new_page(viewport={'width': spot_w, 'height': 844}, is_mobile=True, has_touch=True)
                    check_layout(sp, url)
                    sc = sp.get_by_test_id('profile-cover-frame').bounding_box()
                    sa = sp.get_by_test_id('profile-avatar-frame').bounding_box()
                    assert sc['height'] >= 128 and sa['y'] > sc['y'] + sc['height'], (spot_w, sc, sa)
                    assert sp.evaluate('document.documentElement.scrollWidth <= innerWidth + 1')
                    sp.close()

                role_cases = {
                    'student': ({
                        'Resume reading': '/read/fixture-book',
                        'View my requests': '/requisitions?scope=mine',
                    }, ['Web Fundamentals', 'Intro to Python · Pending Review']),
                    'faculty': ({
                        'View my requests': '/requisitions?scope=mine',
                        'Open course resource': '/book/course-reader',
                    }, ['Computing Handbook · Pending Review', 'Data Structures Reader',
                        'Network Reference · Due in 1 day']),
                    'librarian': ({
                        'Open Circulation Desk': '/librarian',
                        'Open Gate Scanner': '/attendance?view=scanner',
                        'Open review queue': '/requisitions?status=Pending%20Review',
                    }, []),
                    'admin': ({
                        'Open Admin Console': '/admin',
                        'Manage accounts': '/admin?section=accounts',
                        'View indexing status': '/admin?section=indexing',
                    }, []),
                }
                for role, (links, details) in role_cases.items():
                    for width in (320, 1280):
                        page = browser.new_page(viewport={'width': width, 'height': 850})
                        check_role_overview(page, url, role, links, details)
                        page.close()
                photos = browser.new_page(viewport={'width': 390, 'height': 844}, is_mobile=True, has_touch=True)
                try:
                    check_layout(photos, url)
                    check_mobile_photo_uploads(photos)
                    check_visitor_photos(photos, url)
                finally:
                    photos.close()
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
