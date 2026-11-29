from nicegui import ui, app
from ui.theme import apply_theme
from core.config import settings
from core.external_api.dbooks_manager import shutdown_client
from core.auth.jwt_handler import session_user_id, get_current_user_role
from core.auth.entry_gate import require_page_auth, safe_next_path
from core.services.user_telemetry import TELEMETRY_CSS
from core.auth.jwt_handler import clear_user_session
from components.chat_floating import FloatingChat 
from core.external_api.opds_router import opds_router, check_opds_auth
from core.utils.security_utils import is_valid_book_id
from pathlib import Path
from typing import Optional
from fastapi import Request
from fastapi.responses import FileResponse, Response
from fastapi.middleware.cors import CORSMiddleware
import logging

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
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
    "font-src 'self' https://fonts.gstatic.com data:; "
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

# --- PAGE IMPORTS ---
import ui.pages.home as home
import ui.pages.auth as auth
import ui.pages.planner as planner
import ui.pages.admin as admin
import ui.pages.summarizer as summarizer 
import ui.pages.reader_interface as reader
import ui.pages.upload as upload
import ui.pages.chat as chat  
import ui.pages.book_details as book_details
import ui.pages.book_collection as books_collection
import ui.pages.profile as profile
import ui.pages.attendance as attendance
import ui.pages.requisitions as requisitions
import ui.pages.analytics as analytics
import ui.pages.librarian as librarian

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
    return FileResponse(candidate, headers={'Cache-Control': 'private, no-store'})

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

# --- AUTH GUARD HELPER ---
async def check_auth(*, initial_css: str = '') -> bool:
    """Enforce fresh entry authentication before building a protected page."""
    return await require_page_auth(initial_css=initial_css)

# --- ROUTES ---

@ui.page('/login')
async def login_route(next: str = '/'):
    apply_theme()
    await ui.context.client.connected(timeout=10)
    clear_user_session()
    await auth.login_page(next_path=safe_next_path(next))

@ui.page('/signup')
async def signup_route(next: str = '/'):
    apply_theme()
    await ui.context.client.connected(timeout=10)
    clear_user_session()
    await auth.signup_page(next_path=safe_next_path(next))

@ui.page('/')
async def index_page():
    if not await check_auth(): return
    app.storage.client['page_path'] = '/' 
    apply_theme()
    await home.home_page() 
    FloatingChat()

@ui.page('/books')
async def books_route():
    if not await check_auth(): return
    app.storage.client['page_path'] = '/books'
    apply_theme()
    await books_collection.books_page() 
    FloatingChat()

@ui.page('/read/{book_id}')
async def reader_route(
    book_id: str,
    page: Optional[int] = None,
    cfi: Optional[str] = None,
    highlight: Optional[str] = None,
):
    if not await check_auth(): return
    app.storage.client['page_path'] = '/read'
    apply_theme()
    await reader.reader_page(book_id, page=page, cfi=cfi, highlight=highlight)

@ui.page('/profile')
async def profile_route():
    if not await check_auth(initial_css=TELEMETRY_CSS): return
    app.storage.client['page_path'] = '/profile'
    apply_theme()
    await profile.profile_page()
    FloatingChat()

@ui.page('/book/{book_id}')
async def book_detail_route(book_id: str):
    if not await check_auth(): return
    app.storage.client['page_path'] = '/book' 
    apply_theme()
    await book_details.book_page(book_id)
    FloatingChat()

@ui.page('/planner')
async def planner_route():
    if not await check_auth(): return
    app.storage.client['page_path'] = '/planner'
    apply_theme()
    await planner.planner_page()
    FloatingChat()

@ui.page('/upload')
async def upload_page():
    if not await check_auth(): return
    user_role = get_current_user_role()
    if user_role not in ['admin', 'librarian']:
        ui.notify("Document Ingestion is restricted to Librarians and Administrators.", type='warning')
        return ui.navigate.to('/')
    app.storage.client['page_path'] = '/upload'
    apply_theme()
    await upload.upload_page() 
    FloatingChat()

@ui.page('/chat')
async def chat_route():
    if not await check_auth(): return
    app.storage.client['page_path'] = '/chat'
    apply_theme()
    await chat.chat_page()

@ui.page('/summarizer')
async def summarizer_route():
    if not await check_auth(): return
    app.storage.client['page_path'] = '/summarizer'
    apply_theme()
    await summarizer.summarizer_page()
    FloatingChat()

@ui.page('/attendance')
async def attendance_route():
    if not await check_auth(): return
    app.storage.client['page_path'] = '/attendance'
    apply_theme()
    await attendance.attendance_page()
    FloatingChat()

@ui.page('/requisitions')
async def requisitions_route():
    if not await check_auth(): return
    app.storage.client['page_path'] = '/requisitions'
    apply_theme()
    await requisitions.requisitions_page()
    FloatingChat()

@ui.page('/analytics')
async def analytics_route(period: str = '30'):
    if not await check_auth(): return
    user_role = get_current_user_role()
    if user_role not in ['admin', 'librarian', 'faculty']:
        ui.notify("Institutional Analytics is restricted to Faculty, Librarians, and Administrators.", type='warning')
        return ui.navigate.to('/')
    app.storage.client['page_path'] = '/analytics'
    apply_theme()
    await analytics.analytics_page(period=period)
    FloatingChat()

@ui.page('/librarian')
async def librarian_route():
    if not await check_auth(): return
    user_role = get_current_user_role()
    if user_role not in ['admin', 'librarian']:
        ui.notify("The Librarian Operations Console is restricted to Librarians and Administrators.", type='warning')
        return ui.navigate.to('/')
    app.storage.client['page_path'] = '/librarian'
    apply_theme()
    await librarian.librarian_dashboard()

@ui.page('/admin')
async def admin_route():
    if not await check_auth(): return
    user_role = get_current_user_role()
    if user_role == 'librarian':
        ui.notify("Access restricted to IT Administrators. Redirecting to your Librarian Operations Console.", type='info')
        return ui.navigate.to('/librarian')
    if user_role != 'admin':
        ui.notify("Access restricted. The Admin Console is reserved for System Administrators.", type='warning')
        return ui.navigate.to('/')
    app.storage.client['page_path'] = '/admin'
    apply_theme()
    await admin.admin_dashboard()
    FloatingChat()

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
    _ensure_port_available(8080)
    ui.run(
        title="Libre Library",
        favicon="📚",
        host="0.0.0.0",
        port=8080,
        storage_secret=settings.SECRET_KEY,
        session_middleware_kwargs={"max_age": None},
        dark=False,
        reload=settings.RELOAD,
        binding_refresh_interval=0.5,
        reconnect_timeout=30.0,
        uvicorn_reload_excludes=["data/*", "data/**", "data\\*", "data\\**", "chroma_db/*", "chroma_db/**", "chroma_db\\*", "chroma_db\\**", "*.log", "*.sqlite3*", "*all-MiniLM-L6-v2*"]
    )
