"""Cache-busting URL helper for /static assets (PF5)."""

import hashlib
from pathlib import Path
from typing import Dict, Tuple

from core.config import settings

_HASH_CACHE: Dict[Path, Tuple[float, str]] = {}


def static_url(web_path: str) -> str:
    """Append ``?v=<short-sha256>`` to a ``/static/...`` path so updates bust 30-day caches."""
    clean = (web_path or "").strip()
    if not clean.startswith("/static/"):
        return clean
    rel = clean[len("/static/"):].split("?", 1)[0]
    disk_path = settings.BASE_DIR / "static" / rel
    if not disk_path.is_file():
        return clean
    try:
        mtime = disk_path.stat().st_mtime
        cached = _HASH_CACHE.get(disk_path)
        if cached and cached[0] == mtime:
            digest = cached[1]
        else:
            digest = hashlib.sha256(disk_path.read_bytes()).hexdigest()[:8]
            _HASH_CACHE[disk_path] = (mtime, digest)
        sep = "&" if "?" in clean else "?"
        return f"{clean}{sep}v={digest}"
    except Exception:
        return clean
