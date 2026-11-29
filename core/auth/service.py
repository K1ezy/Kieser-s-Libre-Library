"""Deep authentication seam (AU1).

Callers (UI pages, FastAPI routes, CLI tools) interact with this compact interface:
    sign_in, sign_out, current_user, require, register_student, change_password,
    issue_password_reset_code, reset_password_with_code.

Password hashing, NIST 800-63B policy, brute-force throttling, session versioning,
and timeout enforcement stay hidden behind this seam.
"""

import asyncio
from dataclasses import dataclass
import secrets
import time
from typing import Any, Dict, Optional, Tuple

from nicegui import app

from core.auth.jwt_handler import (
    clear_user_session,
    create_access_token,
    get_current_user_info,
    session_user_id,
    set_user_session,
)
from core.auth.passwords import hash_password, validate_password, verify_password
from core.security.rbac_policy import Permission, require_permission

mongo_db: Any = None


def _get_db() -> Any:
    if mongo_db is not None:
        return mongo_db
    from core.database.mongo_manager import mongo_db as _live_db
    return _live_db


class AuthError(ValueError):
    """User-safe authentication or credential error raised across the auth seam."""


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
    shared_device: bool = False,
    client_ip: str = "",
) -> Tuple[Dict[str, Any], str]:
    """Authenticate a user and establish a server-side session.

    Returns ``(user_doc, tab_grant)``. Raises ``AuthError`` with a user-safe message on failure.
    """
    db = _get_db()
    try:
        user = await db.users.authenticate_user(identifier, password, client_ip=client_ip)
    except ValueError as exc:
        raise AuthError(str(exc)) from exc

    token = create_access_token({"sub": user["id"], "role": user.get("role", "student")})
    grant = set_user_session(user, token, shared_device=shared_device)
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
        raise AuthError(str(exc)) from exc
    if not created:
        raise AuthError("Registration failed. Please try again.")
    return created


async def change_password(user_id: str, old_password: str, new_password: str) -> None:
    """Verify the current password, validate the new one, update hash, and bump session_version."""
    try:
        validate_password(new_password)
    except ValueError as exc:
        raise AuthError(str(exc)) from exc
    ok, msg = await _get_db().users.change_user_password(user_id, old_password, new_password)
    if not ok:
        raise AuthError(msg)


async def issue_password_reset_code(staff_user: Dict[str, Any], target_user_id: str) -> str:
    """Issue a one-time password reset code (admin/librarian only) for offline campus LAN recovery."""
    require_permission(staff_user, Permission.MANAGE_RBAC_USERS)
    db = _get_db()
    if db.db is None:
        raise AuthError("Database unavailable.")
    code = f"RST-{secrets.token_hex(4).upper()}"
    code_hash = await asyncio.to_thread(hash_password, code, rounds=10)
    expires_at = time.time() + 3600  # valid for 1 hour
    res = await db.db["users"].update_one(
        {"id": target_user_id},
        {
            "$set": {
                "password_reset_hash": code_hash,
                "password_reset_expires_at": expires_at,
                "must_change_password": True,
            },
            "$inc": {"session_version": 1},
        },
    )
    if not getattr(res, "matched_count", 0):
        raise AuthError("Target user account not found.")
    return code


async def reset_password_with_code(identifier: str, reset_code: str, new_password: str) -> None:
    """Complete a staff-issued one-time password reset and sign out prior sessions."""
    from datetime import datetime, timezone
    from core.auth.rate_limit import RateLimitError, login_throttle

    try:
        validate_password(new_password)
    except ValueError as exc:
        raise AuthError(str(exc)) from exc
    db = _get_db()
    if db.db is None:
        raise AuthError("Database unavailable.")
    try:
        await login_throttle.check_allowed(f"reset:{identifier}", db=db.db)
    except RateLimitError as exc:
        raise AuthError(str(exc)) from exc
    user = await db.users.get_user_by_identifier(identifier)
    if not user:
        await login_throttle.record_failure(f"reset:{identifier}", db=db.db)
        raise AuthError("Invalid identifier or reset code.")
    code_hash = user.get("password_reset_hash") or ""
    expires_at = float(user.get("password_reset_expires_at") or 0.0)
    code_ok = bool(code_hash) and time.time() <= expires_at and await asyncio.to_thread(
        verify_password, reset_code.strip(), code_hash
    )
    if not code_ok:
        await login_throttle.record_failure(f"reset:{identifier}", db=db.db)
        raise AuthError("Invalid or expired reset code.")
    await login_throttle.record_success(f"reset:{identifier}", db=db.db)
    new_hash = await asyncio.to_thread(hash_password, new_password)
    await db.db["users"].update_one(
        {"id": user["id"]},
        {
            "$set": {
                "hashed_password": new_hash,
                "password_hash": new_hash,
                "must_change_password": False,
                "updated_at": datetime.now(timezone.utc),
            },
            "$unset": {"password_reset_hash": "", "password_reset_expires_at": ""},
            "$inc": {"session_version": 1},
        },
    )
