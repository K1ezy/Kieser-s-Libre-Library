from nicegui import ui, app
from core.auth.entry_gate import AUTH_NAVIGATION_SCRIPT
from core.utils.assets import static_url


_CONNECTION_MONITOR_SCRIPT = r"""
<script>
(function() {
    if (window.__libreConnMonitorInstalled) return;
    window.__libreConnMonitorInstalled = true;

    function ensureBanner() {
        var el = document.getElementById('libre-connection-banner');
        if (!el && document.body) {
            el = document.createElement('div');
            el.id = 'libre-connection-banner';
            el.className = 'libre-connection-banner';
            el.setAttribute('role', 'status');
            el.setAttribute('aria-live', 'polite');
            document.body.appendChild(el);
        }
        return el;
    }

    function showDisconnected() {
        var el = ensureBanner();
        if (!el) return;
        el.classList.remove('reconnected');
        el.textContent = 'Connection lost — attempting to reconnect to Libre-Library...';
        el.classList.add('visible');
    }

    function showReconnected() {
        var el = ensureBanner();
        if (!el || !el.classList.contains('visible')) return;
        el.classList.add('reconnected');
        el.textContent = 'Reconnected to Libre-Library.';
        setTimeout(function() { el.classList.remove('visible', 'reconnected'); }, 2500);
    }

    window.addEventListener('offline', showDisconnected);
    window.addEventListener('online', showReconnected);

    // Hook Socket.IO client used by NiceGUI when available
    var tries = 0;
    var timer = setInterval(function() {
        tries += 1;
        if (window.socket && typeof window.socket.on === 'function') {
            clearInterval(timer);
            window.socket.on('disconnect', showDisconnected);
            window.socket.on('reconnect', showReconnected);
            window.socket.on('connect', showReconnected);
        } else if (tries > 40) {
            clearInterval(timer);
        }
    }, 250);
})();
</script>
"""


def _render_theme_head_html(mode: str = "light") -> str:
    app_css = static_url("/static/css/app.css")
    icon_svg = static_url("/static/Libre-Library_icon.svg")
    cropper_css = static_url("/static/js/cropper.min.css")
    cropper_js = static_url("/static/js/cropper.min.js")
    kb_js = static_url("/static/js/keyboard_navigation.js")
    is_dark_js = "true" if mode == "dark" else "false"
    return f"""
    <meta name="viewport" content="width=device-width, initial-scale=1.0, viewport-fit=cover, interactive-widget=resizes-content">
    <meta name="theme-color" content="#4f46e5">
    <meta name="color-scheme" content="{'dark' if mode == 'dark' else 'light'}">
    <meta name="mobile-web-app-capable" content="yes">
    <meta name="apple-mobile-web-app-capable" content="yes">
    <meta name="apple-mobile-web-app-status-bar-style" content="default">
    <script>
        (function() {{
            var isDark = {is_dark_js};
            try {{
                localStorage.setItem('libre_theme_mode', isDark ? 'dark' : 'light');
            }} catch (e) {{}}
            document.documentElement.setAttribute('data-theme', isDark ? 'dark' : 'light');
            document.documentElement.classList.toggle('dark', isDark);
            document.documentElement.style.backgroundColor = isDark ? '#0f172a' : '#f8fafc';
            document.addEventListener('DOMContentLoaded', function() {{
                if (document.body) {{
                    document.body.classList.toggle('body--dark', isDark);
                }}
            }});
        }})();
    </script>
    <link rel="icon" type="image/svg+xml" href="{icon_svg}">
    <link rel="apple-touch-icon" href="{icon_svg}">
    <link rel="manifest" href="/manifest.webmanifest">
    <link rel="stylesheet" href="{app_css}">
    <link rel="stylesheet" href="{cropper_css}">
    <script src="{cropper_js}"></script>
    <script src="{kb_js}" defer></script>
    <script>
        if ('serviceWorker' in navigator) {{
            window.addEventListener('load', function() {{
                navigator.serviceWorker.register('/sw.js', {{ scope: '/' }}).catch(function(err) {{
                    console.warn('Libre PWA service worker registration skipped:', err);
                }});
            }});
        }}
    </script>
    {_CONNECTION_MONITOR_SCRIPT}
"""


# Kept as a compatibility constant for tests inspecting theme head markup.
GLOBAL_THEME_STYLES = _render_theme_head_html("light")


def get_theme_mode() -> str:
    """Return 'light' (default) or 'dark'."""
    try:
        mode = str(app.storage.user.get("theme_mode", "light") or "light").lower()
    except Exception:
        mode = "light"
    return "dark" if mode == "dark" else "light"


def _theme_sync_js(mode: str) -> str:
    is_dark = "true" if mode == "dark" else "false"
    return f"""
        (function() {{
            var isDark = {is_dark};
            try {{ localStorage.setItem('libre_theme_mode', isDark ? 'dark' : 'light'); }} catch (e) {{}}
            document.documentElement.setAttribute('data-theme', isDark ? 'dark' : 'light');
            document.documentElement.classList.toggle('dark', isDark);
            document.documentElement.style.backgroundColor = isDark ? '#0f172a' : '#f8fafc';
            if (document.body) {{
                document.body.classList.toggle('body--dark', isDark);
            }}
            if (window.Quasar && window.Quasar.dark) {{
                window.Quasar.dark.set(isDark);
            }}
        }})();
    """


def set_theme_mode(mode: str) -> str:
    """Persist and apply the user's light or dark preference (D4)."""
    normalized = "dark" if str(mode).lower() == "dark" else "light"
    try:
        app.storage.user["theme_mode"] = normalized
    except Exception:
        pass
    ui.run_javascript(_theme_sync_js(normalized))
    return normalized


def toggle_theme_mode() -> str:
    """Toggle between light and dark mode."""
    return set_theme_mode("light" if get_theme_mode() == "dark" else "dark")


def apply_theme():
    """Apply Libre-Library design tokens, external cacheable CSS, and user theme without flicker."""
    mode = get_theme_mode()
    ui.add_head_html(_render_theme_head_html(mode))
    ui.add_head_html(AUTH_NAVIGATION_SCRIPT)
    ui.colors(
        primary="#4f46e5",
        secondary="#6366f1",
        accent="#7c3aed",
        positive="#059669",
        negative="#dc2626",
        info="#0ea5e9",
        warning="#d97706",
    )
    # Accessible skip-to-content link & main landmark (AX5) on every page
    ui.html(
        '<a href="#main-content" class="skip-link">Skip to main content</a>',
        sanitize=False,
    )
    try:
        from nicegui import context
        context.client.content.props('id="main-content" role="main" tabindex="-1"')
    except Exception:
        pass
    ui.run_javascript(_theme_sync_js(mode))
