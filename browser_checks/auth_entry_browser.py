"""Run with Playwright to catch real browser auth-entry regressions for both personal and shared modes (AU2)."""

import os
import socket
import subprocess
import sys
import time

import httpx
from playwright.sync_api import sync_playwright


def free_port():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


def wait_for_server(url):
    for _ in range(80):
        try:
            if httpx.get(url + '/login', timeout=0.5).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.25)
    raise RuntimeError('Browser auth fixture did not start')


def sign_in(page, *, shared: bool = False):
    if shared:
        page.get_by_text('This is a shared computer').click()
    page.get_by_role('button', name='Sign In').click()
    page.get_by_text('Protected Dashboard').wait_for()


def main():
    port = free_port()
    url = f'http://127.0.0.1:{port}'
    server = subprocess.Popen([sys.executable, '-m', 'browser_checks.auth_entry_fixture', str(port)],
                              stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    try:
        wait_for_server(url)
        with sync_playwright() as playwright:
            launch = {'headless': True}
            if os.environ.get('LIBRE_BROWSER_CHANNEL'):
                launch['channel'] = os.environ['LIBRE_BROWSER_CHANNEL']
            browser = playwright.chromium.launch(**launch)
            try:
                # 1. Personal device mode (default): stays signed in across reloads!
                personal_ctx = browser.new_context()
                personal_page = personal_ctx.new_page()
                personal_page.goto(url + '/')
                personal_page.get_by_role('button', name='Sign In').wait_for()
                assert 'Protected Dashboard' not in personal_page.content()
                sign_in(personal_page, shared=False)

                personal_page.get_by_role('button', name='Books').click()
                personal_page.get_by_text('Protected Books').wait_for()
                personal_page.reload()
                personal_page.get_by_text('Protected Books').wait_for()
                personal_ctx.close()

                # 2. Shared computer mode: reloads and new tabs sign out immediately!
                context = browser.new_context()
                first = context.new_page()
                first.goto(url + '/')
                first.get_by_role('button', name='Sign In').wait_for()
                sign_in(first, shared=True)

                first.get_by_role('button', name='Books').click()
                first.get_by_text('Protected Books').wait_for()
                first.get_by_role('link', name='Dashboard').click()
                first.get_by_text('Protected Dashboard').wait_for()
                first.get_by_role('button', name='Books').click()
                first.get_by_text('Protected Books').wait_for()
                first.reload()
                first.get_by_role('button', name='Sign In').wait_for()
                assert 'Protected Books' not in first.content()

                first.goto(url + '/books?sort=new')
                first.get_by_role('button', name='Sign In').wait_for()
                first.get_by_text('This is a shared computer').click()
                first.get_by_role('button', name='Sign In').click()
                first.get_by_text('Protected Books new').wait_for()

                second = context.new_page()
                second.goto(url + '/')
                second.get_by_role('button', name='Sign In').wait_for()
                first.get_by_role('button', name='Sign In').wait_for()
                assert 'Protected Dashboard' not in second.content()
                context.close()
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
