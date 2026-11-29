from datetime import datetime, timedelta, timezone
from typing import Optional, Dict, Any
import secrets
from fastapi import HTTPException
from jose import JWTError, jwt
from nicegui import app
from core.config import settings

def _get_secret() -> str:
    return settings.JWT_SECRET or settings.SECRET_KEY

ALGORITHM = getattr(settings, "JWT_ALGORITHM", "HS256")
ACCESS_TOKEN_EXPIRE_MINUTES = getattr(settings, "ACCESS_TOKEN_EXPIRE_MINUTES", 60 * 24)

def create_access_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
    """Generates a signed JWT access token with expiration."""
    to_encode = data.copy()
    if expires_delta:
        expire = datetime.now(timezone.utc) + expires_delta
    else:
        expire = datetime.now(timezone.utc) + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    to_encode.update({"exp": expire})
    encoded_jwt = jwt.encode(to_encode, _get_secret(), algorithm=ALGORITHM)
    return encoded_jwt

def verify_token(token: str) -> Optional[Dict[str, Any]]:
    """Decodes and validates a JWT token. Returns payload dict or None if invalid/expired."""
    if not token:
        return None
    try:
        payload = jwt.decode(token, _get_secret(), algorithms=[ALGORITHM])
        return payload
    except JWTError:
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

async def require_api_user_id() -> str:
    """FastAPI dependency: the signed-in user's id, taken from the server-side session.

    API routes must use this and never trust a ``user_id`` sent by the client.
    """
    try:
        if is_user_authenticated():
            user_id = app.storage.user.get('user_id')
            if user_id:
                return str(user_id)
    except (RuntimeError, KeyError):  # no NiceGUI session on this request
        pass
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
    app.storage.user.update({
        'token': token,
        'auth_tab_id': tab_id,
        'auth_grant': grant,
        'user_id': user.get('id'),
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
    for key in ['token', 'auth_tab_id', 'auth_grant', 'user_id', 'role', 'username', 'avatar_url', 'cover_url', 'name', 'program', 'department']:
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
