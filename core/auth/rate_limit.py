"""Brute-force login throttling (Mongo TTL-backed with memory fallback) and per-user rate limiting."""

from collections import deque
from datetime import datetime, timezone
import ipaddress
import math
import time
from typing import Any, Deque, Dict, List, Optional


class RateLimitError(ValueError):
    """Raised when an identifier or IP is temporarily locked out after failed attempts."""

    def __init__(self, message: str, *, retry_after: int = 30) -> None:
        super().__init__(message)
        self.retry_after = max(1, int(retry_after))


class LoginThrottle:
    """
    Throttles failed sign-in attempts per identifier and per IP.
    5 failures -> 30s lockout, doubling up to 15 minutes (900s).
    Backed by MongoDB ``login_attempts`` (with a TTL index on ``updated_at``)
    when a database handle is provided, falling back to an in-memory map otherwise.
    """

    COLLECTION_NAME = "login_attempts"
    TTL_SECONDS = 86400  # 24h retention

    def __init__(
        self,
        *,
        max_failures: int = 5,
        base_lockout_seconds: int = 30,
        max_lockout_seconds: int = 900,
    ) -> None:
        self.max_failures = max_failures
        self.base_lockout_seconds = base_lockout_seconds
        self.max_lockout_seconds = max_lockout_seconds
        self._memory: Dict[str, Dict[str, Any]] = {}

    @staticmethod
    def _keys(identifier: str, ip: str) -> List[str]:
        keys: List[str] = []
        clean_id = (identifier or "").strip().lower()
        clean_ip = (ip or "").strip()
        if clean_id:
            keys.append(f"id:{clean_id}")
        if clean_ip:
            keys.append(f"ip:{clean_ip}")
        return keys

    def _lockout_duration(self, failures: int) -> int:
        if failures < self.max_failures:
            return 0
        exponent = failures - self.max_failures
        return min(self.base_lockout_seconds * (2 ** exponent), self.max_lockout_seconds)

    async def ensure_indexes(self, db: Any) -> None:
        if db is None:
            return
        col = db[self.COLLECTION_NAME]
        await col.create_index("key", unique=True)
        await col.create_index("updated_at", expireAfterSeconds=self.TTL_SECONDS)

    async def check_allowed(
        self,
        identifier: str,
        ip: str = "",
        *,
        db: Any = None,
        now: Optional[float] = None,
    ) -> None:
        ts = time.time() if now is None else float(now)
        max_wait = 0.0
        for key in self._keys(identifier, ip):
            doc = await self._get(key, db=db)
            if doc:
                locked_until = float(doc.get("locked_until") or 0.0)
                if locked_until > ts:
                    max_wait = max(max_wait, locked_until - ts)
        if max_wait > 0:
            wait_secs = max(1, math.ceil(max_wait))
            raise RateLimitError(
                f"Too many failed sign-in attempts. Please wait {wait_secs} seconds and try again.",
                retry_after=wait_secs,
            )

    async def record_failure(
        self,
        identifier: str,
        ip: str = "",
        *,
        db: Any = None,
        now: Optional[float] = None,
    ) -> int:
        ts = time.time() if now is None else float(now)
        dt_now = datetime.fromtimestamp(ts, tz=timezone.utc)
        highest_lockout = 0
        for key in self._keys(identifier, ip):
            doc = await self._get(key, db=db)
            failures = int((doc or {}).get("failures") or 0) + 1
            lockout = self._lockout_duration(failures)
            locked_until = ts + lockout if lockout > 0 else 0.0
            highest_lockout = max(highest_lockout, lockout)
            record = {
                "key": key,
                "failures": failures,
                "locked_until": locked_until,
                "updated_at": dt_now,
            }
            if db is not None:
                await db[self.COLLECTION_NAME].update_one(
                    {"key": key},
                    {"$set": record},
                    upsert=True,
                )
            else:
                self._memory[key] = record
        return highest_lockout

    async def record_success(
        self,
        identifier: str,
        ip: str = "",
        *,
        db: Any = None,
    ) -> None:
        # Clear only the per-identifier counter so an attacker with a valid account
        # cannot reset their IP counter while password-spraying other accounts.
        clean_id = (identifier or "").strip().lower()
        if not clean_id:
            return
        key = f"id:{clean_id}"
        if db is not None:
            await db[self.COLLECTION_NAME].delete_one({"key": key})
        else:
            self._memory.pop(key, None)

    def reset(self) -> None:
        self._memory.clear()

    async def _get(self, key: str, *, db: Any = None) -> Optional[Dict[str, Any]]:
        if db is not None:
            return await db[self.COLLECTION_NAME].find_one({"key": key})
        return self._memory.get(key)


class SlidingWindowLimiter:
    """In-process per-user sliding window rate limiter for expensive API endpoints."""

    def __init__(self, *, max_calls: int = 10, window_seconds: float = 60.0) -> None:
        self.max_calls = max_calls
        self.window_seconds = float(window_seconds)
        self._buckets: Dict[str, Deque[float]] = {}

    def check_and_consume(self, key: str, *, now: Optional[float] = None) -> Optional[int]:
        """Returns None if allowed, or Retry-After seconds if the limit is exceeded."""
        ts = time.monotonic() if now is None else float(now)
        cutoff = ts - self.window_seconds
        bucket = self._buckets.setdefault(key, deque())
        while bucket and bucket[0] <= cutoff:
            bucket.popleft()
        if len(bucket) >= self.max_calls:
            retry_after = max(1, math.ceil(self.window_seconds - (ts - bucket[0])))
            return retry_after
        bucket.append(ts)
        return None

    def reset(self) -> None:
        self._buckets.clear()


def _is_trusted_proxy(ip_str: str, allow_spec: str) -> bool:
    """Return True if ip_str matches an exact IP, CIDR range, or '*' in allow_spec."""
    clean_ip = (ip_str or "").strip()
    if not clean_ip:
        return False
    tokens = [tok.strip() for tok in (allow_spec or "").split(",") if tok.strip()]
    if "*" in tokens:
        return True
    if clean_ip == "localhost":
        return any(t in ("127.0.0.1", "::1", "localhost") for t in tokens)
    try:
        addr = ipaddress.ip_address(clean_ip)
    except ValueError:
        return clean_ip in tokens
    for tok in tokens:
        if tok == "localhost" and clean_ip in ("127.0.0.1", "::1"):
            return True
        try:
            if "/" in tok:
                if addr in ipaddress.ip_network(tok, strict=False):
                    return True
            elif addr == ipaddress.ip_address(tok):
                return True
        except ValueError:
            continue
    return False


def _default_trusted_proxies() -> str:
    try:
        from core.config import settings
        return getattr(settings, "FORWARDED_ALLOW_IPS", "127.0.0.1,::1") or "127.0.0.1,::1"
    except Exception:
        return "127.0.0.1,::1"


def extract_client_ip(request: Any, *, trusted_proxies: Optional[str] = None) -> str:
    """Extract client IP from a Starlette/FastAPI request.

    Only honors X-Forwarded-For when the direct peer matches FORWARDED_ALLOW_IPS,
    and walks hops right-to-left to return the first untrusted client IP so a
    caller cannot spoof leftmost X-Forwarded-For entries to bypass rate limits.
    """
    if request is None:
        return ""
    try:
        client = getattr(request, "client", None)
        peer_ip = str(getattr(client, "host", "") or "").strip()
        allow_spec = trusted_proxies if trusted_proxies is not None else _default_trusted_proxies()
        if _is_trusted_proxy(peer_ip, allow_spec):
            forwarded = request.headers.get("x-forwarded-for") if hasattr(request, "headers") else None
            if forwarded:
                hops = [h.strip() for h in str(forwarded).split(",") if h.strip()]
                if hops:
                    if allow_spec.strip() == "*":
                        return hops[-1]
                    for hop in reversed(hops):
                        if not _is_trusted_proxy(hop, allow_spec):
                            return hop
                    return hops[0]
        if peer_ip:
            return peer_ip
    except Exception:
        pass
    return ""


login_throttle = LoginThrottle()
explain_rate_limiter = SlidingWindowLimiter(max_calls=10, window_seconds=60.0)
