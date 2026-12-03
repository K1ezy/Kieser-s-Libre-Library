"""Append-only SQLite schema, tamper-resistance triggers, WAL mode, and rolling backups for telemetry."""

from __future__ import annotations

import datetime
import logging
import sqlite3
import threading
from pathlib import Path
from typing import Any, Dict, List

logger = logging.getLogger("TELEMETRY_STORE")

_BACKUP_LOCK = threading.Lock()
_LAST_BACKUP_DAY: Dict[str, str] = {}


def normalize_account_key(email: str = "", username: str = "") -> str:
    """Stable account identifier that survives user_id UUID rotation."""
    raw = (email or username or "").strip().lower()
    return raw


def configure_connection(conn: sqlite3.Connection) -> None:
    """Enables crash-safe WAL journaling and busy timeout."""
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA busy_timeout=5000")


def _ensure_column(conn: sqlite3.Connection, table: str, column: str, col_def: str) -> None:
    existing = {row[1] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    if column not in existing:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {col_def}")


def ensure_durable_schema(conn: sqlite3.Connection) -> None:
    """Creates append-only tables, indexes, account_key columns, and anti-delete/monotonic triggers."""
    configure_connection(conn)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS user_daily_telemetry (
            user_id TEXT NOT NULL,
            activity_date TEXT NOT NULL,
            login_count INTEGER NOT NULL DEFAULT 0,
            pages_read INTEGER NOT NULL DEFAULT 0,
            books_touched INTEGER NOT NULL DEFAULT 0,
            last_seen_at TEXT,
            account_key TEXT NOT NULL DEFAULT '',
            PRIMARY KEY (user_id, activity_date)
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS user_book_progress (
            user_id TEXT NOT NULL,
            book_id TEXT NOT NULL,
            current_page INTEGER NOT NULL DEFAULT 1,
            total_pages INTEGER NOT NULL DEFAULT 100,
            is_finished INTEGER NOT NULL DEFAULT 0,
            updated_at TEXT NOT NULL,
            PRIMARY KEY (user_id, book_id)
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS user_viewed_pages (
            user_id TEXT NOT NULL,
            book_id TEXT NOT NULL,
            activity_year INTEGER NOT NULL,
            page_number INTEGER NOT NULL,
            first_viewed_date TEXT NOT NULL,
            account_key TEXT NOT NULL DEFAULT '',
            PRIMARY KEY (user_id, book_id, activity_year, page_number)
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS user_session_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT NOT NULL,
            account_key TEXT NOT NULL DEFAULT '',
            activity_date TEXT NOT NULL,
            started_at TEXT NOT NULL,
            source TEXT NOT NULL DEFAULT 'web'
        )
    """)

    # Non-destructive migrations for pre-existing databases
    _ensure_column(conn, "user_daily_telemetry", "account_key", "TEXT NOT NULL DEFAULT ''")
    _ensure_column(conn, "user_viewed_pages", "account_key", "TEXT NOT NULL DEFAULT ''")

    # Indexes for fast lookup by user_id OR stable account_key
    conn.execute("CREATE INDEX IF NOT EXISTS idx_telemetry_user_date ON user_daily_telemetry (user_id, activity_date)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_telemetry_acct_date ON user_daily_telemetry (account_key, activity_date)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_viewed_pages_user_date ON user_viewed_pages (user_id, first_viewed_date)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_viewed_pages_acct_date ON user_viewed_pages (account_key, first_viewed_date)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_session_events_user_date ON user_session_events (user_id, activity_date)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_session_events_acct_date ON user_session_events (account_key, activity_date)")

    # Tamper-resistance triggers: history is strictly append-only and counters are monotonic
    conn.execute("""
        CREATE TRIGGER IF NOT EXISTS trg_no_delete_daily_telemetry
        BEFORE DELETE ON user_daily_telemetry
        BEGIN
            SELECT RAISE(ABORT, 'Telemetry history is append-only and cannot be deleted');
        END
    """)
    conn.execute("""
        CREATE TRIGGER IF NOT EXISTS trg_monotonic_daily_telemetry
        BEFORE UPDATE ON user_daily_telemetry
        WHEN NEW.login_count < OLD.login_count OR NEW.pages_read < OLD.pages_read
        BEGIN
            SELECT RAISE(ABORT, 'Telemetry counters are monotonic and cannot be reduced');
        END
    """)
    conn.execute("""
        CREATE TRIGGER IF NOT EXISTS trg_no_delete_viewed_pages
        BEFORE DELETE ON user_viewed_pages
        BEGIN
            SELECT RAISE(ABORT, 'Viewed pages history is append-only and cannot be deleted');
        END
    """)
    conn.execute("""
        CREATE TRIGGER IF NOT EXISTS trg_no_delete_session_events
        BEFORE DELETE ON user_session_events
        BEGIN
            SELECT RAISE(ABORT, 'Session event log is append-only and cannot be deleted');
        END
    """)
    conn.execute("""
        CREATE TRIGGER IF NOT EXISTS trg_immutable_session_events
        BEFORE UPDATE ON user_session_events
        BEGIN
            SELECT RAISE(ABORT, 'Session event log is immutable');
        END
    """)


def ensure_daily_backup(db_path: str | Path, keep: int = 14) -> Path | None:
    """Takes at most one crash-safe online SQLite backup per day and prunes snapshots beyond `keep`."""
    src_path = Path(db_path)
    if not src_path.exists() or src_path.stat().st_size == 0:
        return None
    # Skip backups for temp test DBs outside the workspace
    if "temp" in str(src_path).lower() or "pytest" in str(src_path).lower():
        return None

    today_key = datetime.date.today().isoformat()
    resolved_key = str(src_path.resolve())
    with _BACKUP_LOCK:
        if _LAST_BACKUP_DAY.get(resolved_key) == today_key:
            return None
        backup_dir = src_path.parent / "data" / "backups" / "telemetry"
        try:
            backup_dir.mkdir(parents=True, exist_ok=True)
            dest = backup_dir / f"telemetry_{today_key}.db"
            if not dest.exists():
                with sqlite3.connect(str(src_path), timeout=5.0) as src_conn:
                    with sqlite3.connect(str(dest), timeout=5.0) as dst_conn:
                        src_conn.backup(dst_conn)
            _LAST_BACKUP_DAY[resolved_key] = today_key

            # Retain only the newest `keep` daily backups
            snapshots = sorted(backup_dir.glob("telemetry_*.db"), reverse=True)
            for stale in snapshots[keep:]:
                try:
                    stale.unlink()
                except OSError:
                    pass
            return dest
        except Exception as exc:
            logger.debug("Daily telemetry backup skipped: %s", exc)
            return None


def export_user_history_dict(conn: sqlite3.Connection, user_id: str, account_key: str = "") -> Dict[str, Any]:
    """Builds a portable JSON-serializable snapshot of a user's full session & page-view history."""
    acct = normalize_account_key(account_key)
    if acct:
        daily = conn.execute(
            """
            SELECT activity_date, SUM(login_count) AS login_count,
                   MAX(pages_read) AS legacy_pages_read, MAX(books_touched) AS books_touched,
                   MAX(last_seen_at) AS last_seen_at
            FROM user_daily_telemetry
            WHERE user_id = ? OR (account_key != '' AND account_key = ?)
            GROUP BY activity_date
            ORDER BY activity_date ASC
            """,
            (str(user_id), acct),
        ).fetchall()
        views = conn.execute(
            """
            SELECT first_viewed_date, COUNT(DISTINCT book_id || ':' || page_number) AS unique_pages
            FROM user_viewed_pages
            WHERE user_id = ? OR (account_key != '' AND account_key = ?)
            GROUP BY first_viewed_date
            ORDER BY first_viewed_date ASC
            """,
            (str(user_id), acct),
        ).fetchall()
        sessions = conn.execute(
            """
            SELECT activity_date, started_at, source
            FROM user_session_events
            WHERE user_id = ? OR (account_key != '' AND account_key = ?)
            ORDER BY started_at ASC
            """,
            (str(user_id), acct),
        ).fetchall()
    else:
        daily = conn.execute(
            """
            SELECT activity_date, login_count, pages_read AS legacy_pages_read, books_touched, last_seen_at
            FROM user_daily_telemetry
            WHERE user_id = ?
            ORDER BY activity_date ASC
            """,
            (str(user_id),),
        ).fetchall()
        views = conn.execute(
            """
            SELECT first_viewed_date, COUNT(DISTINCT book_id || ':' || page_number) AS unique_pages
            FROM user_viewed_pages
            WHERE user_id = ?
            GROUP BY first_viewed_date
            ORDER BY first_viewed_date ASC
            """,
            (str(user_id),),
        ).fetchall()
        sessions = conn.execute(
            """
            SELECT activity_date, started_at, source
            FROM user_session_events
            WHERE user_id = ?
            ORDER BY started_at ASC
            """,
            (str(user_id),),
        ).fetchall()

    view_map = {r["first_viewed_date"]: int(r["unique_pages"] or 0) for r in views}
    days: List[Dict[str, Any]] = []
    seen_dates = set()
    for r in daily:
        d = r["activity_date"]
        seen_dates.add(d)
        days.append({
            "date": d,
            "sessions": int(r["login_count"] or 0),
            "unique_pages_viewed": max(int(r["legacy_pages_read"] or 0), view_map.get(d, 0)),
            "books_touched": int(r["books_touched"] or 0),
            "last_seen_at": r["last_seen_at"],
        })
    for d, cnt in sorted(view_map.items()):
        if d not in seen_dates:
            days.append({"date": d, "sessions": 0, "unique_pages_viewed": cnt, "books_touched": 0, "last_seen_at": None})
    days.sort(key=lambda item: item["date"])

    return {
        "exported_at": datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).isoformat(timespec="seconds"),
        "user_id": str(user_id),
        "account_key": acct,
        "total_active_days": len(days),
        "total_sessions": sum(d["sessions"] for d in days),
        "total_unique_pages_viewed": sum(d["unique_pages_viewed"] for d in days),
        "daily_activity": days,
        "session_events": [dict(s) for s in sessions],
    }
