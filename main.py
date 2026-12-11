from nicegui import ui, app
from ui.theme import apply_theme, apply_theme_head
from core.config import settings
from core.external_api.dbooks_manager import shutdown_client
from core.auth.jwt_handler import session_user_id, get_current_user_role
from core.auth.entry_gate import login_url_for_current_page, require_page_auth, safe_next_path
from core.security.rbac_policy import Permission, has_permission
from core.services.user_telemetry import TELEMETRY_CSS
from core.auth.jwt_handler import clear_user_session
from core.external_api.opds_router import opds_router, check_opds_auth
from core.utils.security_utils import is_valid_book_id
from pathlib import Path
from typing import Optional
from fastapi import Request
from fastapi.responses import FileResponse, RedirectResponse, Response
from fastapi.middleware.cors import CORSMiddleware
import logging
import time

logger = logging.getLogger(__name__)

# Enable NiceGUI orjson serializer to transparently handle BSON ObjectId as strings
try:
    import nicegui.json.orjson_wrapper as nicegui_json
    from bson import ObjectId
    _orig_orjson_converter = nicegui_json._orjson_converter

    def _safe_orjson_converter(obj):
        if isinstance(obj, ObjectId):
            return str(obj)
        return _orig_orjson_converter(obj)

    nicegui_json._orjson_converter = _safe_orjson_converter
except Exception:
    pass

# High-Performance HTTP Compression: Gzip compresses HTML, JSON, CSS, and JS over mobile network
from starlette.middleware.gzip import GZipMiddleware
app.add_middleware(GZipMiddleware, minimum_size=1000)

_CSP_REPORT_ONLY = (
    "default-src 'self'; "
    "script-src 'self' 'unsafe-inline' 'unsafe-eval'; "
    "style-src 'self' 'unsafe-inline'; "
    "font-src 'self' data:; "
    "img-src 'self' data: blob: https:; "
    "connect-src 'self' ws: wss:; "
    "frame-src 'self'; "
    "frame-ancestors 'self'"
)


class SecurityHeadersMiddleware:
    """Attach baseline browser security headers to HTTP responses without buffering streams."""

    def __init__(self, asgi_app):
        self.app = asgi_app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers_dict = {k.lower(): v for k, v in scope.get("headers", [])}
        forwarded_proto = headers_dict.get(b"x-forwarded-proto", b"").decode("latin1").split(",")[0].strip().lower()
        is_https = scope.get("scheme") == "https" or forwarded_proto == "https"

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                raw_headers = list(message.get("headers", []))
                existing = {k.lower() for k, _ in raw_headers}
                additions = [
                    (b"x-content-type-options", b"nosniff"),
                    (b"referrer-policy", b"same-origin"),
                    (b"x-frame-options", b"SAMEORIGIN"),
                    (b"permissions-policy", b"camera=(self), microphone=(), geolocation=()"),
                    (b"content-security-policy-report-only", _CSP_REPORT_ONLY.encode("latin1")),
                ]
                if is_https:
                    additions.append((b"strict-transport-security", b"max-age=31536000; includeSubDomains"))
                for name, value in additions:
                    if name not in existing:
                        raw_headers.append((name, value))
                message = {**message, "headers": raw_headers}
            await send(message)

        await self.app(scope, receive, send_with_headers)


app.add_middleware(SecurityHeadersMiddleware)

# CORS: only origins listed in CORS_ALLOWED_ORIGINS. The app's own pages (including
# through an ngrok tunnel) are same-origin and need no entry; a wildcard here would let
# any other tunnel make credentialed requests.
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.get_cors_origins(),
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)

# Register OPDS 1.2 Catalog Router for E-Readers (KOReader, Moon+ Reader, Apple Books)
app.include_router(opds_router)

# Register High-Throughput Reading Progress Synchronization API
from core.external_api.progress_router import progress_router
app.include_router(progress_router)

# Register Interactive Text Highlighting & Annotations Engine API
from core.external_api.annotations_router import annotations_router
app.include_router(annotations_router)

# --- LAZY PAGE LOADER (avoids importing all 15 page modules before port 8080 binds) ---
import importlib
from functools import lru_cache


@lru_cache(maxsize=None)
def _page(name: str):
    return importlib.import_module(f'ui.pages.{name}')

BASE_DIR = Path(__file__).resolve().parent

# --- STATIC FILES (30-day client browser caching for zero-latency asset loads) ---
ORGANIZED_BOOKS_DIR = BASE_DIR / 'data' / 'books'
if not ORGANIZED_BOOKS_DIR.exists():
    ORGANIZED_BOOKS_DIR.mkdir(parents=True, exist_ok=True)
@app.get('/static_books/{book_id}/{file_path:path}', include_in_schema=False)
async def protected_book_file(book_id: str, file_path: str, request: Request):
    """Serve catalog files only to signed-in users or authenticated OPDS readers."""
    authorized = await session_user_id() is not None
    if not authorized and request.headers.get('authorization'):
        authorized = await check_opds_auth(request, allow_initial_setup=False)
    if not authorized:
        return Response(
            'Sign in to access library materials.', status_code=401,
            headers={'WWW-Authenticate': 'Basic realm="Libre-Library Books"',
                     'Cache-Control': 'no-store'},
        )

    root = ORGANIZED_BOOKS_DIR.resolve()
    if not is_valid_book_id(book_id):
        return Response(status_code=404)
    folder = (root / book_id).resolve()
    candidate = (folder / file_path).resolve()
    if folder.parent != root or not candidate.is_relative_to(folder) or not candidate.is_file():
        return Response(status_code=404)
    is_cover = candidate.stem.lower() == 'cover' and candidate.suffix.lower() in {'.jpg', '.jpeg', '.png', '.webp'}
    cache_control = 'private, max-age=86400' if is_cover else 'private, no-store'
    return FileResponse(candidate, headers={'Cache-Control': cache_control})


@app.get('/protected_ids/{target_user_id}/{side}', include_in_schema=False)
async def protected_physical_id_file(
    target_user_id: str,
    side: str,
    request: Request,
    exp: Optional[int] = None,
    sig: Optional[str] = None,
):
    """Serve physical ID images strictly to owner/staff via short-lived signed same-origin request."""
    current_uid = await session_user_id()
    if current_uid is None:
        return Response('Sign in required.', status_code=401, headers={'Cache-Control': 'no-store'})
    role = get_current_user_role()
    if str(current_uid) != str(target_user_id) and role not in ('admin', 'librarian'):
        return Response('Forbidden.', status_code=403, headers={'Cache-Control': 'no-store'})

    # Block cross-site hotlinking and direct top-level browser address-bar downloads
    sec_fetch_site = (request.headers.get('sec-fetch-site') or '').lower()
    sec_fetch_dest = (request.headers.get('sec-fetch-dest') or '').lower()
    if sec_fetch_site == 'cross-site' or sec_fetch_dest == 'document':
        return Response('Direct download not permitted.', status_code=403, headers={'Cache-Control': 'no-store'})

    from core.utils.media_handler import resolve_user_physical_id_path, verify_physical_id_signature
    if not exp or not sig or not verify_physical_id_signature(target_user_id, side, str(current_uid), exp, sig):
        return Response('Expired or invalid view token.', status_code=403, headers={'Cache-Control': 'no-store'})

    candidate = resolve_user_physical_id_path(target_user_id, side)
    if candidate is None:
        return Response(status_code=404)
    return FileResponse(
        candidate,
        headers={
            'Cache-Control': 'no-store, no-cache, must-revalidate, max-age=0',
            'Pragma': 'no-cache',
            'Content-Disposition': 'inline',
            'Cross-Origin-Resource-Policy': 'same-origin',
            'X-Robots-Tag': 'noindex, nofollow',
        },
    )

STATIC_DIR = BASE_DIR / 'static'
if not STATIC_DIR.exists():
    STATIC_DIR.mkdir(parents=True, exist_ok=True)
app.add_static_files('/static', STATIC_DIR, max_cache_age=2592000)

# --- PWA: serve manifest and service worker from the root so the worker controls
# the whole app ('/') scope, and the install prompt becomes available on mobile. ---
@app.get('/healthz', include_in_schema=False)
async def healthz():
    """Liveness and database connectivity check for container health probes."""
    from core.database.mongo_manager import mongo_db
    if mongo_db.client is not None:
        try:
            await mongo_db.client.admin.command('ping')
        except Exception as exc:
            logger.warning("Health check DB ping failed: %s", exc)
            return Response(
                content='{"status":"degraded","db":"unreachable"}',
                status_code=503,
                media_type='application/json',
            )
    return {"status": "ok"}


@app.get('/manifest.webmanifest', include_in_schema=False)
async def pwa_manifest():
    return FileResponse(
        STATIC_DIR / 'manifest.webmanifest',
        media_type='application/manifest+json',
        headers={'Cache-Control': 'public, max-age=86400'},
    )

@app.get('/sw.js', include_in_schema=False)
async def pwa_service_worker():
    return FileResponse(
        STATIC_DIR / 'sw.js',
        media_type='application/javascript',
        headers={'Service-Worker-Allowed': '/', 'Cache-Control': 'no-cache'},
    )

# --- AUTH GUARD HELPER & ROUTE DECORATOR (AR3) ---
async def check_auth(*, initial_css: str = '') -> bool:
    """Enforce fresh entry authentication before building a protected page."""
    return await require_page_auth(initial_css=initial_css)


def protected_page(
    path: str,
    *,
    permission: Optional[Permission] = None,
    floating_chat: bool = True,
    page_path: Optional[str] = None,
    initial_css: str = '',
    deny_message: str = 'Access restricted for your account role.',
    librarian_redirect: Optional[str] = None,
):
    """Central route decorator: enforces session auth, RBAC permission, theme, and floating chat."""
    from functools import wraps

    resolved_page_path = page_path or path

    def decorator(func):
        @ui.page(path)
        @wraps(func)
        async def wrapper(*args, **kwargs):
            apply_theme_head()
            if not await check_auth(initial_css=initial_css):
                return RedirectResponse(login_url_for_current_page(), status_code=303)
            if permission is not None:
                user_role = get_current_user_role()
                if not has_permission(user_role, permission):
                    if librarian_redirect and user_role == 'librarian':
                        ui.notify(
                            'Access restricted to IT Administrators. Redirecting to your Librarian Operations Console.',
                            type='info',
                        )
                        return ui.navigate.to(librarian_redirect)
                    ui.notify(deny_message, type='warning')
                    return ui.navigate.to('/')
            app.storage.client['page_path'] = resolved_page_path
            apply_theme()
            content_el = None
            try:
                content_el = ui.context.client.content
                content_el.classes(add='libre-page-pending', remove='libre-page-ready libre-page-leaving')
            except Exception:
                content_el = None
            t0 = time.perf_counter()
            try:
                await func(*args, **kwargs)
            finally:
                if content_el is not None:
                    content_el.classes(remove='libre-page-pending libre-page-leaving', add='libre-page-ready')
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            logger.debug("Rendered %s in %.1fms", resolved_page_path, elapsed_ms)
            if floating_chat:
                from components.chat_floating import FloatingChat
                FloatingChat()

        return wrapper

    return decorator


# --- ROUTES ---

@ui.page('/login')
async def login_route(next: str = '/'):
    apply_theme()
    clear_user_session()
    await _page('auth').login_page(next_path=safe_next_path(next))

@ui.page('/signup')
async def signup_route(next: str = '/'):
    apply_theme()
    clear_user_session()
    await _page('auth').signup_page(next_path=safe_next_path(next))

@protected_page('/')
async def index_page():
    await _page('home').home_page()

@protected_page('/books')
async def books_route(
    q: str = '',
    fmt: str = 'All',
    shelf: str = 'All',
    sort: str = 'Newest',
    tab: str = 'all',
):
    await _page('book_collection').books_page(q=q, fmt=fmt, shelf=shelf, sort=sort, tab=tab)

@protected_page('/read/{book_id}', page_path='/read', floating_chat=False)
async def reader_route(
    book_id: str,
    page: Optional[int] = None,
    cfi: Optional[str] = None,
    highlight: Optional[str] = None,
):
    await _page('reader_interface').reader_page(book_id, page=page, cfi=cfi, highlight=highlight)

@protected_page('/profile', initial_css=TELEMETRY_CSS)
async def profile_route():
    await _page('profile').profile_page()

@protected_page('/profile/{user_id}', page_path='/profile', floating_chat=False)
async def visitor_profile_route(user_id: str):
    await _page('profile').visitor_profile_page(user_id)

@protected_page('/book/{book_id}', page_path='/book')
async def book_detail_route(book_id: str):
    await _page('book_details').book_page(book_id)

@protected_page('/planner')
async def planner_route():
    await _page('planner').planner_page()

@protected_page('/planner/multiple-choice')
async def planner_multiple_choice_route(topic: Optional[str] = None):
    await _page('planner').planner_multiple_choice_page(topic_id=topic)

@protected_page('/planner/flashcards')
async def planner_flashcards_route(topic: Optional[str] = None):
    await _page('planner').planner_flashcards_page(topic_id=topic)

@protected_page(
    '/upload',
    permission=Permission.INGEST_AND_EDIT_CATALOG,
    deny_message='Document Ingestion is restricted to Librarians and Administrators.',
)
async def upload_page():
    await _page('upload').upload_page()

@protected_page('/chat', floating_chat=False)
async def chat_route():
    await _page('chat').chat_page()

@protected_page('/summarizer')
async def summarizer_route():
    await _page('summarizer').summarizer_page()

@protected_page('/attendance')
async def attendance_route(view: str = ''):
    await _page('attendance').attendance_page(view=view)

@protected_page('/requisitions')
async def requisitions_route(scope: str = '', status: str = ''):
    await _page('requisitions').requisitions_page(scope=scope, status=status)

@protected_page(
    '/analytics',
    permission=Permission.VIEW_CURRICULAR_ANALYTICS,
    deny_message='Institutional Analytics is restricted to Faculty, Librarians, and Administrators.',
)
async def analytics_route(period: str = '30'):
    await _page('analytics').analytics_page(period=period)

@protected_page(
    '/librarian',
    permission=Permission.OPERATE_CIRCULATION_DESK,
    floating_chat=False,
    deny_message='The Librarian Operations Console is restricted to Librarians and Administrators.',
)
async def librarian_route():
    await _page('librarian').librarian_dashboard()

@protected_page(
    '/admin',
    permission=Permission.MANAGE_RBAC_USERS,
    deny_message='Access restricted. The Admin Console is reserved for System Administrators.',
    librarian_redirect='/librarian',
)
async def admin_route(section: str = ''):
    await _page('admin').admin_dashboard(section=section)

# --- STARTUP & SHUTDOWN LIFECYCLE ---
from app_startup import init_app_startup, shutdown_app

@app.on_startup
async def startup():
    await init_app_startup()

@app.on_shutdown
async def shutdown():
    await shutdown_client()
    await shutdown_app()

def _ensure_port_available(port: int = 8080):
    """Keep an existing server running if another instance is launched."""
    import socket
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        if s.connect_ex(('127.0.0.1', port)) == 0:
            raise SystemExit(f"Port {port} is already in use. The running Libre-Library server was left untouched.")

if __name__ in {"__main__", "__mp_main__"}:
    _ensure_port_available(settings.PORT)
    try:
        from nicegui import core as _nicegui_core
        _eio = getattr(getattr(_nicegui_core, 'sio', None), 'eio', None)
        if _eio is not None:
            _eio.ping_interval = 25
            _eio.ping_timeout = 60
    except Exception:
        pass
    ui.run(
        title="Libre Library",
        favicon=STATIC_DIR / 'Libre-Library_icon.svg',
        host="0.0.0.0",
        port=settings.PORT,
        storage_secret=settings.SECRET_KEY,
        session_middleware_kwargs={
            "max_age": None,
            "https_only": settings.SESSION_HTTPS_ONLY,
            "same_site": "lax",
        },
        dark=False,
        reload=settings.RELOAD,
        binding_refresh_interval=0.5,
        reconnect_timeout=300.0,
        proxy_headers=True,
        forwarded_allow_ips=settings.FORWARDED_ALLOW_IPS,
        uvicorn_reload_excludes=["data/*", "data/**", "data\\*", "data\\**", "chroma_db/*", "chroma_db/**", "chroma_db\\*", "chroma_db\\**", "*.log", "*.sqlite3*", "*all-MiniLM-L6-v2*"]
    )
