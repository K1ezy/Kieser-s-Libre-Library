"""Unified authentication seam for Libre-Library."""

from core.auth.service import (
    AuthError,
    SignupForm,
    change_password,
    current_user,
    register_student,
    require,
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
]
