import time
import asyncio
import hashlib
import hmac
import re
from pathlib import Path
from typing import Tuple, Optional, Any
import logging

logger = logging.getLogger("MEDIA_HANDLER")

BASE_DIR = Path(__file__).resolve().parent.parent.parent
STATIC_UPLOADS = BASE_DIR / 'static' / 'uploads'
AVATAR_DIR = STATIC_UPLOADS / 'avatars'
COVER_DIR = STATIC_UPLOADS / 'covers'
USER_ID_DIR = BASE_DIR / 'data' / 'user_ids'

AVATAR_DIR.mkdir(parents=True, exist_ok=True)
COVER_DIR.mkdir(parents=True, exist_ok=True)
USER_ID_DIR.mkdir(parents=True, exist_ok=True)

MAX_AVATAR_SIZE = 20 * 1024 * 1024  # 20MB
MAX_COVER_SIZE = 20 * 1024 * 1024   # 20MB
MAX_PHYSICAL_ID_SIZE = 5 * 1024 * 1024  # 5MB high-definition physical ID

ALLOWED_EXTENSIONS = {'.jpg', '.jpeg', '.png', '.webp'}
ALLOWED_MIME_TYPES = {'image/jpeg', 'image/png', 'image/webp', 'image/x-png', 'image/pjpeg'}


def _has_valid_image_magic(file_bytes: bytes) -> bool:
    """Verifies real JPEG, PNG, or WebP magic bytes to block disguised scripts/HTML uploads."""
    if len(file_bytes) < 12:
        return False
    if file_bytes.startswith(b"\xff\xd8\xff"):
        return True  # JPEG
    if file_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
        return True  # PNG
    if file_bytes[:4] == b"RIFF" and file_bytes[8:12] == b"WEBP":
        return True  # WebP
    return False


def validate_image(file_name: str, file_bytes: bytes, max_size: int, mime_type: Optional[str] = None) -> Tuple[bool, str, str]:
    """Validates file size, extension, mime-type, and binary image magic header."""
    if not file_bytes:
        return False, "Uploaded file is empty.", ""

    if len(file_bytes) > max_size:
        max_mb = max_size // (1024 * 1024)
        return False, f"File exceeds maximum allowed size of {max_mb}MB.", ""

    ext = Path(file_name).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        return False, f"Unsupported file extension '{ext}'. Allowed: JPEG, PNG, WebP.", ""

    if mime_type and mime_type.lower() not in ALLOWED_MIME_TYPES:
        return False, f"Unsupported image MIME type '{mime_type}'.", ""

    if not _has_valid_image_magic(file_bytes):
        return False, "File content is not a valid JPEG, PNG, or WebP image.", ""

    return True, "", ext


def save_user_avatar(user_id: str, file_name: str, file_bytes: bytes, mime_type: Optional[str] = None) -> Tuple[bool, str]:
    """
    Saves user profile avatar to static/uploads/avatars/ with size & type validation.
    Returns (success, url_or_error_message).
    """
    valid, err, ext = validate_image(file_name, file_bytes, MAX_AVATAR_SIZE, mime_type)
    if not valid:
        return False, err

    try:
        clean_ext = ext if ext in ('.jpg', '.png', '.webp') else '.png'
        safe_uid = re.sub(r'[^a-zA-Z0-9_\-]', '', str(user_id)) or "anonymous"
        filename = f"{safe_uid}_avatar{clean_ext}"
        dest_path = AVATAR_DIR / filename
        dest_path.write_bytes(file_bytes)
        
        # Cache-busted static URL
        url = f"/static/uploads/avatars/{filename}?t={time.time_ns()}"
        return True, url
    except Exception as e:
        logger.error(f"Save Avatar Error: {e}")
        return False, f"Failed to save avatar image: {str(e)}"


def save_user_cover(user_id: str, file_name: str, file_bytes: bytes, mime_type: Optional[str] = None) -> Tuple[bool, str]:
    """
    Saves user cover banner to static/uploads/covers/ with size & type validation.
    Returns (success, url_or_error_message).
    """
    valid, err, ext = validate_image(file_name, file_bytes, MAX_COVER_SIZE, mime_type)
    if not valid:
        return False, err

    try:
        clean_ext = ext if ext in ('.jpg', '.png', '.webp') else '.jpg'
        safe_uid = re.sub(r'[^a-zA-Z0-9_\-]', '', str(user_id)) or "anonymous"
        filename = f"{safe_uid}_cover{clean_ext}"
        dest_path = COVER_DIR / filename
        dest_path.write_bytes(file_bytes)
        
        # Cache-busted static URL
        url = f"/static/uploads/covers/{filename}?t={time.time_ns()}"
        return True, url
    except Exception as e:
        logger.error(f"Save Cover Error: {e}")
        return False, f"Failed to save cover image: {str(e)}"


def save_user_media(user_id: str, file_bytes: bytes, file_name: str, media_type: str = "avatar") -> Tuple[bool, str, Optional[str]]:
    """
    Unified media handler dispatching to save_user_avatar or save_user_cover.
    Returns (success, message_or_error, relative_url).
    """
    if media_type == "avatar":
        success, res = save_user_avatar(user_id, file_name, file_bytes)
        return (True, "Avatar saved successfully", res) if success else (False, res, None)
    else:
        success, res = save_user_cover(user_id, file_name, file_bytes)
        return (True, "Cover saved successfully", res) if success else (False, res, None)


async def async_save_user_media(user_id: str, file_bytes: bytes, file_name: str, media_type: str = "avatar") -> Tuple[bool, str, Optional[str]]:
    """Non-blocking async variant of save_user_media executing disk I/O in thread pool."""
    return await asyncio.to_thread(save_user_media, user_id, file_bytes, file_name, media_type)


def _safe_uid_token(user_id: str) -> str:
    return re.sub(r'[^a-zA-Z0-9_\-]', '', str(user_id or ''))


def resolve_user_physical_id_path(user_id: str, side: str) -> Optional[Path]:
    """Resolves a stored front/back physical ID image inside private data/user_ids/ safely."""
    clean_side = (side or '').strip().lower()
    safe_uid = _safe_uid_token(user_id)
    if clean_side not in ('front', 'back') or not safe_uid:
        return None
    root = USER_ID_DIR.resolve()
    for ext in ('.jpg', '.jpeg', '.png', '.webp'):
        candidate = (root / f"{safe_uid}_{clean_side}{ext}").resolve()
        if candidate.parent == root and candidate.is_file():
            return candidate
    return None


def save_user_physical_id(
    user_id: str,
    side: str,
    file_name: str,
    file_bytes: bytes,
    mime_type: Optional[str] = None,
) -> Tuple[bool, str, Optional[str]]:
    """
    Saves high-definition front or back physical ID image in private, gitignored `data/user_ids/`.
    Returns (success, message_or_error, protected_url).
    """
    clean_side = (side or '').strip().lower()
    if clean_side not in ('front', 'back'):
        return False, "Invalid ID side (expected 'front' or 'back').", None
    safe_uid = _safe_uid_token(user_id)
    if not safe_uid:
        return False, "Invalid user account ID.", None

    valid, err, ext = validate_image(file_name, file_bytes, MAX_PHYSICAL_ID_SIZE, mime_type)
    if not valid:
        return False, err, None

    try:
        USER_ID_DIR.mkdir(parents=True, exist_ok=True)
        clean_ext = '.jpg' if ext in ('.jpg', '.jpeg') else ext
        # Remove any stale file for the same side with a different extension
        for old_ext in ('.jpg', '.jpeg', '.png', '.webp'):
            old_path = USER_ID_DIR / f"{safe_uid}_{clean_side}{old_ext}"
            if old_path.exists() and old_ext != clean_ext:
                try:
                    old_path.unlink()
                except OSError:
                    pass
        dest = USER_ID_DIR / f"{safe_uid}_{clean_side}{clean_ext}"
        dest.write_bytes(file_bytes)
        url = f"/protected_ids/{safe_uid}/{clean_side}?t={int(time.time())}"
        return True, f"Physical ID ({clean_side}) saved securely.", url
    except Exception as e:
        logger.error("Save physical ID error: %s", e)
        return False, f"Failed to save physical ID image: {e}", None


async def async_save_user_physical_id(
    user_id: str,
    side: str,
    file_name: str,
    file_bytes: bytes,
    mime_type: Optional[str] = None,
) -> Tuple[bool, str, Optional[str]]:
    return await asyncio.to_thread(save_user_physical_id, user_id, side, file_name, file_bytes, mime_type)


def sign_physical_id_view_url(
    target_user_id: str,
    side: str,
    viewer_user_id: str,
    ttl_seconds: int = 90,
) -> str:
    """Issues a short-lived HMAC-signed URL bound to a specific viewer, target user, and card side."""
    from core.config import settings
    safe_target = _safe_uid_token(target_user_id)
    clean_side = (side or '').strip().lower()
    exp = int(time.time()) + max(15, int(ttl_seconds))
    msg = f"{safe_target}|{clean_side}|{str(viewer_user_id)}|{exp}".encode("utf-8")
    sig = hmac.new(settings.SECRET_KEY.encode("utf-8"), msg, hashlib.sha256).hexdigest()[:32]
    return f"/protected_ids/{safe_target}/{clean_side}?exp={exp}&sig={sig}"


def verify_physical_id_signature(
    target_user_id: str,
    side: str,
    viewer_user_id: str,
    exp: int,
    sig: str,
) -> bool:
    """Validates a short-lived HMAC signature for viewing a physical ID image."""
    from core.config import settings
    if not sig or not exp or int(time.time()) > int(exp):
        return False
    safe_target = _safe_uid_token(target_user_id)
    clean_side = (side or '').strip().lower()
    msg = f"{safe_target}|{clean_side}|{str(viewer_user_id)}|{int(exp)}".encode("utf-8")
    expected = hmac.new(settings.SECRET_KEY.encode("utf-8"), msg, hashlib.sha256).hexdigest()[:32]
    return hmac.compare_digest(expected, str(sig))


async def extract_upload_file(e: Any) -> Tuple[str, bytes]:
    """
    Robustly extracts the filename and binary byte payload from a NiceGUI UploadEventArguments object
    across both NiceGUI 1.x (content) and NiceGUI 2.x+ (file: FileUpload) APIs.
    """
    # 1. Resolve file-like or FileUpload object
    file_obj = getattr(e, 'file', None)
    if file_obj is None and hasattr(e, 'files') and e.files:
        file_obj = e.files[0]
    if file_obj is None:
        file_obj = getattr(e, 'content', None)

    # 2. Resolve filename
    file_name = getattr(e, 'name', None) or getattr(file_obj, 'name', 'uploaded_image.png')

    # 3. Read binary bytes safely
    raw_bytes = b''
    if file_obj is not None:
        if hasattr(file_obj, 'read'):
            res = file_obj.read()
            raw_bytes = await res if asyncio.iscoroutine(res) else res
        elif hasattr(file_obj, 'getvalue'):
            raw_bytes = file_obj.getvalue()
        elif isinstance(file_obj, (bytes, bytearray)):
            raw_bytes = bytes(file_obj)

    return file_name, raw_bytes


