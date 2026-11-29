"""Shared NIST 800-63B password policy and bcrypt seam for Libre-Library."""

from typing import Union
import bcrypt

MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_BYTES = 72

# Compact offline blocklist of the most common weak passwords (checked case-insensitively).
COMMON_PASSWORDS = frozenset({
    "password", "password1", "password12", "password123", "passw0rd",
    "12345678", "123456789", "1234567890", "00000000", "11111111", "87654321",
    "qwerty12", "qwerty123", "qwertyui", "qwertyuiop", "abc12345", "abcdef12",
    "admin123", "admin1234", "administrator", "root1234", "letmein1", "letmein123",
    "welcome1", "welcome123", "iloveyou", "sunshine", "princess", "football",
    "baseball", "monkey12", "dragon12", "trustno1", "changeme", "default1",
    "student1", "student123", "faculty1", "librarian", "nemsu123", "libre123",
    "librelibrary", "libre-library",
})


def validate_password(password: str) -> None:
    """Validate a candidate password under NIST 800-63B rules without stripping whitespace."""
    if not isinstance(password, str) or len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"Password must be at least {MIN_PASSWORD_LENGTH} characters long.")
    if len(password.encode("utf-8")) > MAX_PASSWORD_BYTES:
        raise ValueError(f"Password must be at most {MAX_PASSWORD_BYTES} bytes long.")
    if password.lower() in COMMON_PASSWORDS:
        raise ValueError("This password is too common. Please choose a more unique passphrase.")


def hash_password(password: str, *, rounds: int = 12) -> str:
    """Validate and bcrypt-hash a password without modifying whitespace."""
    validate_password(password)
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt(rounds=rounds)).decode("utf-8")


def verify_password(password: str, stored_hash: Union[str, bytes]) -> bool:
    """Verify a plaintext password against a stored bcrypt hash without stripping."""
    if not password or not stored_hash:
        return False
    raw_bytes = password.encode("utf-8")
    if len(raw_bytes) > MAX_PASSWORD_BYTES:
        return False
    hash_bytes = stored_hash.encode("utf-8") if isinstance(stored_hash, str) else stored_hash
    try:
        return bcrypt.checkpw(raw_bytes, hash_bytes)
    except (ValueError, TypeError):
        return False
