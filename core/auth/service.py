"""Deep authentication seam (AU1).

Callers (UI pages, FastAPI routes, CLI tools) interact with this compact interface:
    sign_in, sign_out, current_user, require, register_student, change_password.

Password hashing, NIST 800-63B policy, brute-force throttling, session versioning,
and timeout enforcement stay hidden behind this seam.
"""

from dataclasses import dataclass
from typing import Any, Dict, Optional, Tuple

from nicegui import app

from core.auth.jwt_handler import (
    clear_user_session,
    create_access_token,
    get_current_user_info,
    session_user_id,
    set_user_session,
)
from core.auth.passwords import validate_password
from core.security.rbac_policy import Permission, require_permission

mongo_db: Any = None


def _get_db() -> Any:
    if mongo_db is not None:
        return mongo_db
    from core.database.mongo_manager import mongo_db as _live_db
    return _live_db


class AuthError(ValueError):
    """User-safe authentication or credential error raised across the auth seam."""

    def __init__(self, message: str, *, retry_after: Optional[int] = None) -> None:
        super().__init__(message)
        self.retry_after = int(retry_after) if retry_after is not None else None


@dataclass(frozen=True)
class SignupForm:
    full_name: str
    institutional_id: str
    username: str
    email: str
    password: str
    program: str = "BSCS"
    year_level: str = "1st Year"


async def sign_in(
    identifier: str,
    password: str,
    *,
    client_ip: str = "",
) -> Tuple[Dict[str, Any], str]:
    """Authenticate a user and establish a server-side session.

    Returns ``(user_doc, tab_grant)``. Raises ``AuthError`` with a user-safe message on failure.
    """
    db = _get_db()
    try:
        user = await db.users.authenticate_user(identifier, password, client_ip=client_ip)
    except ValueError as exc:
        retry_after = getattr(exc, "retry_after", None)
        raise AuthError(str(exc), retry_after=retry_after) from exc

    token = create_access_token({"sub": user["id"], "role": user.get("role", "student")})
    grant = set_user_session(user, token)
    try:
        await db.users.update_user_last_login(user["id"])
    except Exception:
        pass
    return user, grant


async def sign_out(*, everywhere: bool = False) -> None:
    """Clear the current browser session, and optionally revoke sessions on all devices."""
    user_id = None
    try:
        user_id = app.storage.user.get("user_id")
    except (RuntimeError, KeyError):
        user_id = None
    if everywhere and user_id:
        await _get_db().users.revoke_user_sessions(str(user_id))
    clear_user_session()


async def current_user() -> Optional[Dict[str, Any]]:
    """Resolve the active signed-in user (freshly checked against DB) for pages and FastAPI routes."""
    uid = await session_user_id()
    if not uid:
        return None
    info = get_current_user_info()
    info["id"] = uid
    return info


async def require(permission: Permission) -> Dict[str, Any]:
    """Return the signed-in user if they hold ``permission``; raise AuthError or PermissionError."""
    user = await current_user()
    if not user:
        raise AuthError("Sign in required.")
    require_permission(user, permission)
    return user


async def register_student(form: SignupForm) -> Dict[str, Any]:
    """Self-register a new student account (role is always 'student')."""
    try:
        validate_password(form.password)
        created = await _get_db().users.register_student(
            username=form.username,
            email=form.email,
            password=form.password,
            institutional_id=form.institutional_id,
            name=form.full_name,
            program=form.program,
            year_level=form.year_level,
        )
    except ValueError as exc:
        retry_after = getattr(exc, "retry_after", None)
        raise AuthError(str(exc), retry_after=retry_after) from exc
    if not created:
        raise AuthError("Registration failed. Please try again.")
    return created


async def change_password(user_id: str, old_password: str, new_password: str) -> None:
    """Verify the current password, validate the new one, update hash, and bump session_version."""
    try:
        validate_password(new_password)
    except ValueError as exc:
        retry_after = getattr(exc, "retry_after", None)
        raise AuthError(str(exc), retry_after=retry_after) from exc
    ok, msg = await _get_db().users.change_user_password(user_id, old_password, new_password)
    if not ok:
        raise AuthError(msg)
