"""Check the real profile heatmap layout and refresh behavior in Chromium."""

import os
import socket
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone

import httpx
from playwright.sync_api import sync_playwright

from browser_checks.handheld_phase1_browser import check_initial_control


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
    desktop.wait_for_timeout(240)
    mid1_m31 = card.evaluate("""el => {
        const m = getComputedStyle(el).transform.match(/matrix3d\\(([^)]+)\\)/);
        return m ? parseFloat(m[1].split(',')[8]) : 0;
    }""")
    desktop.wait_for_timeout(560)
    # Click 2: 180deg -> 360deg (continues clockwise full 360° back to Front instead of reversing)
    card.click()
    assert not card.evaluate("el => el.classList.contains('is-flipped')")
    assert scene.evaluate("el => el.style.getPropertyValue('--flip-y').trim()") == '360deg'
    desktop.wait_for_timeout(240)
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
            launch = {'headless': True}
            if os.environ.get('LIBRE_BROWSER_CHANNEL'):
                launch['channel'] = os.environ['LIBRE_BROWSER_CHANNEL']
            browser = playwright.chromium.launch(**launch)
            try:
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
                # Verify smooth compositor-thread 360° clockwise flip & mobile GPU optimizations on handheld viewport
                mobile.locator('[data-testid="inspect-id-btn"]').click()
                m_modal = mobile.locator('[data-testid="physical-id-modal"]')
                m_modal.wait_for(state='visible', timeout=5000)
                m_card = mobile.locator('[data-testid="physical-id-flip-card"]')
                m_scene = mobile.locator('[data-testid="physical-id-scene"]')
                assert m_card.evaluate("el => getComputedStyle(el).willChange") == 'transform'
                assert m_card.evaluate("el => getComputedStyle(el).touchAction") == 'manipulation'
                assert m_modal.evaluate("el => getComputedStyle(el.querySelector('.libre-id-glare')).display") == 'none'
                m_card.click()
                assert m_scene.evaluate("el => el.style.getPropertyValue('--flip-y').trim()") == '180deg'
                mobile.wait_for_timeout(180)
                m_mid1 = m_card.evaluate("""el => {
                    const m = getComputedStyle(el).transform.match(/matrix3d\\(([^)]+)\\)/);
                    return m ? parseFloat(m[1].split(',')[8]) : 0;
                }""")
                mobile.wait_for_timeout(500)
                m_card.click()
                assert m_scene.evaluate("el => el.style.getPropertyValue('--flip-y').trim()") == '360deg'
                mobile.wait_for_timeout(180)
                m_mid2 = m_card.evaluate("""el => {
                    const m = getComputedStyle(el).transform.match(/matrix3d\\(([^)]+)\\)/);
                    return m ? parseFloat(m[1].split(',')[8]) : 0;
                }""")
                assert m_mid1 != 0 and m_mid2 != 0 and (m_mid1 * m_mid2) < 0, (m_mid1, m_mid2)
                mobile.close()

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
