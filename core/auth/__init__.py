"""Unified authentication seam for Libre-Library."""

from core.auth.service import (
    AuthError,
    SignupForm,
    change_password,
    current_user,
    issue_password_reset_code,
    register_student,
    require,
    reset_password_with_code,
    sign_in,
    sign_out,
)

__all__ = [
    "AuthError",
    "SignupForm",
    "sign_in",
    "sign_out",
    "current_user",
    "require",
    "register_student",
    "change_password",
    "issue_password_reset_code",
    "reset_password_with_code",
]
