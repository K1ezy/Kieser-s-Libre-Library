"""Run with Playwright to catch real browser auth-entry regressions."""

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


def sign_in(page):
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
                # Stays signed in across reloads within session timeouts
                personal_ctx = browser.new_context()
                personal_page = personal_ctx.new_page()
                personal_page.goto(url + '/')
                personal_page.get_by_role('button', name='Sign In').wait_for()
                assert 'Protected Dashboard' not in personal_page.content()
                sign_in(personal_page)

                personal_page.get_by_role('button', name='Books').click()
                personal_page.get_by_text('Protected Books').wait_for()
                personal_page.reload()
                personal_page.get_by_text('Protected Books').wait_for()
                personal_ctx.close()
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
