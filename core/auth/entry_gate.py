"""Require a fresh sign-in for each browser entry into Libre-Library.

NiceGUI's ``app.storage.user`` survives browser visits and is shared by tabs. A
valid JWT alone must therefore never authorize a protected page. The browser
keeps an opaque grant only while navigating within the current tab; the server
also binds that grant to NiceGUI's tab ID. Reloads and new visits sign out.
"""

import hmac
from typing import Optional
from urllib.parse import urlencode, unquote, urlsplit, urlunsplit

from nicegui import app, ui

from core.auth.jwt_handler import (
    clear_user_session,
    is_session_within_timeouts,
    is_user_authenticated,
    refresh_session_account,
)


GRANT_KEY = 'libre_auth_grant'
CONTINUE_KEY = 'libre_internal_navigation'
AUTH_NAVIGATION_SCRIPT = r'''<script>
    (function() {
        if (window.__libreAuthNavigationInstalled) return;
        window.__libreAuthNavigationInstalled = true;
        const grantKey = 'libre_auth_grant';
        const continuationKey = 'libre_internal_navigation';
        const markNavigation = function(url, target) {
            if (target && target !== '_self') return;
            try {
                const destination = new URL(url, location.href);
                if (destination.origin !== location.origin) return;
                sessionStorage.setItem(continuationKey, JSON.stringify({
                    path: destination.pathname + destination.search,
                    at: Date.now(),
                }));
            } catch (_) {}
        };
        const nativeOpen = window.open;
        window.open = function(url, target, features) {
            if (target === '_self') markNavigation(url, target);
            return nativeOpen.call(window, url, target, features);
        };
        document.addEventListener('click', function(event) {
            const link = event.target.closest && event.target.closest('a[href]');
            if (link && !event.defaultPrevented && !event.ctrlKey && !event.metaKey &&
                !event.shiftKey && !event.altKey && link.target !== '_blank') {
                markNavigation(link.href, link.target);
            }
        });
        window.addEventListener('pagehide', function() {
            if (!sessionStorage.getItem(continuationKey)) {
                sessionStorage.removeItem(grantKey);
            }
        });
    })();
</script>'''
_PAGE_PATHS = {
    '/', '/books', '/profile', '/planner', '/upload', '/chat',
    '/summarizer', '/attendance', '/requisitions', '/analytics',
    '/librarian', '/admin',
}


def safe_next_path(value: str) -> str:
    """Accept only a local protected page as a post-login destination."""
    if not isinstance(value, str) or not value.startswith('/') or value.startswith('//'):
        return '/'
    if any(ord(char) < 32 or char == '\\' for char in value):
        return '/'
    parsed = urlsplit(value)
    decoded = unquote(parsed.path)
    if parsed.scheme or parsed.netloc or decoded.startswith('//') or '\\' in decoded:
        return '/'
    if parsed.path not in _PAGE_PATHS and not (
        (parsed.path.startswith('/book/') or parsed.path.startswith('/read/'))
        and len(parsed.path.split('/')) == 3
        and parsed.path.split('/')[2]
    ):
        return '/'
    return urlunsplit(('', '', parsed.path, parsed.query, ''))


def login_url_for_current_page() -> str:
    request = ui.context.client.request
    destination = safe_next_path(request.url.path + (f'?{request.url.query}' if request.url.query else ''))
    return '/login?' + urlencode({'next': destination})


def grant_matches(
    stored: dict,
    tab_id: str,
    browser_grant: str,
    continuing: bool,
    *,
    now: Optional[float] = None,
) -> bool:
    """Pure comparison used by the route guard and regression tests.

    Personal devices (``shared_device is False``) stay signed in across reloads within
    the idle (30 min) and absolute (12 h) timeouts. Shared computers (``shared_device``
    True or unspecified legacy state) require the same connected tab and internal navigation.
    """
    if not is_session_within_timeouts(stored, now=now):
        return False
    if stored.get('shared_device') is False:
        return bool(stored.get('auth_grant') or stored.get('user_id'))
    server_grant = stored.get('auth_grant')
    return bool(
        continuing and tab_id and browser_grant and server_grant
        and stored.get('auth_tab_id') == tab_id
        and hmac.compare_digest(str(server_grant), str(browser_grant))
    )


async def require_page_auth(*, initial_css: str = '') -> bool:
    """Authorize a page only after its tab has connected, before rendering it."""
    if initial_css:
        # Include public styles in the initial response, before waiting for a socket.
        ui.add_css(initial_css)
    ui.add_head_html(AUTH_NAVIGATION_SCRIPT)
    client = ui.context.client
    await client.connected(timeout=10)
    try:
        state = await ui.run_javascript(f"""(() => {{
            const grant = sessionStorage.getItem('{GRANT_KEY}') || '';
            let continuation = null;
            try {{ continuation = JSON.parse(sessionStorage.getItem('{CONTINUE_KEY}')); }} catch (_) {{}}
            sessionStorage.removeItem('{CONTINUE_KEY}');
            const continuing = !!continuation &&
                continuation.path === location.pathname + location.search &&
                Date.now() - continuation.at >= 0 &&
                Date.now() - continuation.at < 15000;
            return {{ grant, continuing }};
        }})()""", timeout=5)
    except Exception:
        state = {}
    if not isinstance(state, dict):
        state = {}

    if not (
        is_user_authenticated()
        and grant_matches(app.storage.user, client.tab_id or '', state.get('grant', ''), state.get('continuing', False))
        and await refresh_session_account()
    ):
        destination = login_url_for_current_page()
        clear_user_session()
        ui.navigate.to(destination)
        return False
    return True
