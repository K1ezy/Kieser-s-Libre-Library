import base64
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json
import secrets
import time
from typing import Optional, Dict, Any
from fastapi import HTTPException
from nicegui import app
from core.config import settings

def _get_secret() -> str:
    return settings.JWT_SECRET or settings.SECRET_KEY

ALGORITHM = getattr(settings, "JWT_ALGORITHM", "HS256")
ACCESS_TOKEN_EXPIRE_MINUTES = getattr(settings, "ACCESS_TOKEN_EXPIRE_MINUTES", 60 * 24)
IDLE_TIMEOUT_SECONDS = 30 * 60       # 30 minutes of inactivity
ABSOLUTE_TIMEOUT_SECONDS = 12 * 3600  # 12 hours maximum session lifetime


def is_session_within_timeouts(stored: Dict[str, Any], *, now: Optional[float] = None) -> bool:
    """Pure check that a session has not exceeded its idle or absolute timeout."""
    ts = time.time() if now is None else float(now)
    issued_at = stored.get('issued_at')
    if issued_at is not None and (ts - float(issued_at)) > ABSOLUTE_TIMEOUT_SECONDS:
        return False
    last_active_at = stored.get('last_active_at')
    if last_active_at is not None and (ts - float(last_active_at)) > IDLE_TIMEOUT_SECONDS:
        return False
    return True


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(segment: str) -> bytes:
    padding = "=" * (-len(segment) % 4)
    return base64.urlsafe_b64decode(segment + padding)


def create_access_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
    """Generates an HMAC-SHA256 signed token with UTC expiration."""
    to_encode = data.copy()
    if expires_delta:
        expire = datetime.now(timezone.utc) + expires_delta
    else:
        expire = datetime.now(timezone.utc) + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    to_encode["exp"] = int(expire.timestamp())
    header_b64 = _b64url_encode(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode("utf-8"))
    payload_b64 = _b64url_encode(json.dumps(to_encode, separators=(",", ":"), default=str).encode("utf-8"))
    signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
    sig = hmac.new(_get_secret().encode("utf-8"), signing_input, hashlib.sha256).digest()
    return f"{header_b64}.{payload_b64}.{_b64url_encode(sig)}"


def verify_token(token: str) -> Optional[Dict[str, Any]]:
    """Verifies an HMAC-SHA256 signed token and checks expiration. Returns payload or None."""
    if not token or not isinstance(token, str):
        return None
    parts = token.split(".")
    if len(parts) != 3:
        return None
    header_b64, payload_b64, sig_b64 = parts
    try:
        header = json.loads(_b64url_decode(header_b64))
        if not isinstance(header, dict) or header.get("alg") != "HS256":
            return None
        signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
        expected_sig = _b64url_encode(hmac.new(_get_secret().encode("utf-8"), signing_input, hashlib.sha256).digest())
        if not hmac.compare_digest(sig_b64, expected_sig):
            return None
        payload = json.loads(_b64url_decode(payload_b64))
        if not isinstance(payload, dict):
            return None
        exp = payload.get("exp")
        if exp is None or float(exp) <= datetime.now(timezone.utc).timestamp():
            return None
        return payload
    except Exception:
        return None

def is_user_authenticated() -> bool:
    """
    Checks if the current session has a valid, unexpired token.
    Automatically cleans up expired tokens if encountered.
    """
    token = app.storage.user.get('token')
    if not token:
        return False
    payload = verify_token(token)
    if not payload:
        # Stale or invalid token - clear session auth keys
        clear_user_session()
        return False
    return True

_SESSION_ACCOUNT_KEYS = ('role', 'username', 'name', 'avatar_url', 'cover_url', 'program', 'department')
_SESSION_ACCOUNT_CACHE_TTL = 15.0
_SESSION_ACCOUNT_CACHE_MAX = 512
_SESSION_ACCOUNT_CACHE: Dict[tuple, tuple[float, Dict[str, Any]]] = {}


def invalidate_session_account_cache(user_id: Optional[str] = None) -> None:
    """Clear cached session-account records for one user or all users."""
    if user_id is None:
        _SESSION_ACCOUNT_CACHE.clear()
        return
    uid = str(user_id)
    for key in [k for k in _SESSION_ACCOUNT_CACHE if k[0] == uid]:
        _SESSION_ACCOUNT_CACHE.pop(key, None)


async def refresh_session_account() -> bool:
    """Re-read the signed-in account so role changes, deletion and deactivation
    take effect quickly while avoiding redundant DB hits on asset bursts.
    Clears the session and returns False when the account no longer qualifies."""
    if not is_session_within_timeouts(app.storage.user):
        clear_user_session()
        return False
    user_id = app.storage.user.get('user_id')
    if not user_id:
        return False
    uid = str(user_id)
    from core.database.mongo_manager import mongo_db  # local import: mongo_manager is heavy
    cache_key = (uid, id(mongo_db.users))
    now_mono = time.monotonic()
    cached = _SESSION_ACCOUNT_CACHE.get(cache_key)
    if cached is not None and cached[0] > now_mono:
        account = cached[1]
    else:
        account = await mongo_db.users.get_session_account(uid)
        if account and account.get('is_active') is not False:
            if len(_SESSION_ACCOUNT_CACHE) >= _SESSION_ACCOUNT_CACHE_MAX:
                expired = [k for k, (exp, _) in _SESSION_ACCOUNT_CACHE.items() if exp <= now_mono]
                for k in expired:
                    _SESSION_ACCOUNT_CACHE.pop(k, None)
                if len(_SESSION_ACCOUNT_CACHE) >= _SESSION_ACCOUNT_CACHE_MAX:
                    _SESSION_ACCOUNT_CACHE.pop(next(iter(_SESSION_ACCOUNT_CACHE)), None)
            _SESSION_ACCOUNT_CACHE[cache_key] = (now_mono + _SESSION_ACCOUNT_CACHE_TTL, account)
    if not account or account.get('is_active') is False:
        invalidate_session_account_cache(uid)
        clear_user_session()
        return False
    stored_version = app.storage.user.get('session_version')
    if stored_version is not None and int(account.get('session_version') or 0) != int(stored_version):
        invalidate_session_account_cache(uid)
        clear_user_session()
        return False
    fresh = {key: account.get(key) or '' for key in _SESSION_ACCOUNT_KEYS}
    fresh['role'] = fresh['role'] or 'student'
    fresh['name'] = fresh['name'] or fresh['username']
    changed = {key: value for key, value in fresh.items() if app.storage.user.get(key) != value}
    now_ts = time.time()
    last_active = float(app.storage.user.get('last_active_at') or 0.0)
    if (now_ts - last_active) >= 60.0:  # avoid disk churn on rapid clicks
        changed['last_active_at'] = now_ts
    if changed:  # write only on change: user storage is persisted to disk
        app.storage.user.update(changed)
    return True

async def session_user_id() -> Optional[str]:
    """The signed-in user's id for a plain HTTP request, or None. Never trusts client input."""
    try:
        if is_user_authenticated() and await refresh_session_account():
            return str(app.storage.user['user_id'])
    except (RuntimeError, KeyError):  # no NiceGUI session on this request
        pass
    return None

async def require_api_user_id() -> str:
    """FastAPI dependency: the signed-in user's id, taken from the server-side session.

    API routes must use this and never trust a ``user_id`` sent by the client.
    """
    user_id = await session_user_id()
    if user_id:
        return user_id
    raise HTTPException(status_code=401, detail='Sign in required.', headers={'Cache-Control': 'no-store'})

def set_user_session(user: dict, token: str) -> str:
    """
    Sets user authentication details in app.storage.user.
    Preserves theme and client preferences.
    """
    from nicegui import context

    tab_id = context.client.tab_id
    if not tab_id:
        raise RuntimeError('A connected browser tab is required to sign in')
    grant = secrets.token_urlsafe(32)
    now_ts = time.time()
    app.storage.user.update({
        'token': token,
        'auth_tab_id': tab_id,
        'auth_grant': grant,
        'issued_at': now_ts,
        'last_active_at': now_ts,
        'user_id': user.get('id'),
        'session_version': int(user.get('session_version') or 0),
        'role': user.get('role', 'user'),
        'username': user.get('username', ''),
        'avatar_url': user.get('avatar_url') or '',
        'cover_url': user.get('cover_url') or '',
        'name': user.get('name') or user.get('username', ''),
        'program': user.get('program') or '',
        'department': user.get('department') or '',
    })
    uid = user.get('id')
    if uid:
        invalidate_session_account_cache(str(uid))
        try:
            from core.services.user_telemetry import telemetry_engine
            telemetry_engine.record_session_login(str(uid))
        except Exception:
            pass
    return grant

def clear_user_session():
    """
    Safely clears authentication credentials from user storage while preserving
    client session state.
    """
    had_credentials = bool(app.storage.user.get('token') or app.storage.user.get('auth_grant'))
    prev_uid = app.storage.user.get('user_id')
    if prev_uid:
        invalidate_session_account_cache(str(prev_uid))
    for key in [
        'token', 'auth_tab_id', 'auth_grant', 'issued_at', 'last_active_at',
        'user_id', 'session_version', 'role', 'username', 'avatar_url', 'cover_url', 'name',
        'program', 'department',
    ]:
        app.storage.user.pop(key, None)
    if not had_credentials:
        return
    # A new browser visit revokes the shared login for every open tab.
    try:
        from nicegui import context
        from nicegui.client import Client

        current = context.client
        session_id = current.request.session.get('id')
        if not session_id:
            return
        for client in list(Client.instances.values()):
            if (client is not current and client.tab_id != current.tab_id
                    and client.has_socket_connection
                    and client.request.session.get('id') == session_id):
                client.open('/login')
    except (RuntimeError, KeyError, AttributeError):
        pass

def get_current_user_info() -> Dict[str, Any]:
    """Returns basic auth info for the currently logged in user."""
    return {
        'user_id': app.storage.user.get('user_id'),
        'username': app.storage.user.get('username'),
        'name': app.storage.user.get('name'),
        'avatar_url': app.storage.user.get('avatar_url', ''),
        'role': app.storage.user.get('role', 'user'),
        'is_admin': app.storage.user.get('role') == 'admin'
    }

def get_current_user_role() -> str:
    """Returns normalized role of currently logged in user (defaults to 'student')."""
    try:
        role = app.storage.user.get('role', 'student')
    except Exception:
        return 'student'
    if not role or str(role).lower() in ('user', 'none', ''):
        return 'student'
    return str(role).lower().strip()

def has_role(allowed_roles: list) -> bool:
    """Verifies if the current user possesses one of the allowed roles."""
    current = get_current_user_role()
    return current in [str(r).lower().strip() for r in allowed_roles]

