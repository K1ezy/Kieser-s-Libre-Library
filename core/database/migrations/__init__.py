"""Numbered, idempotent MongoDB schema migrations with a schema_migrations ledger (DB4)."""

from datetime import datetime, timezone
import logging
from typing import Any, Awaitable, Callable, Dict, List, Tuple

logger = logging.getLogger("DB_MIGRATIONS")


def _to_utc_datetime(value: Any) -> datetime:
    if isinstance(value, datetime):
        return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(float(value), tz=timezone.utc)
    return datetime.now(timezone.utc)


async def m001_canonical_user_fields(db: Any) -> Dict[str, int]:
    """DB1: Backfill canonical user fields (hashed_password, name, institutional_id, lowercase role)."""
    updated = 0
    cursor = db["users"].find({})
    docs = await cursor.to_list(length=10000)
    for doc in docs:
        patch: Dict[str, Any] = {}
        if not doc.get("hashed_password"):
            fallback_hash = doc.get("password_hash") or doc.get("password")
            if fallback_hash:
                patch["hashed_password"] = fallback_hash
        if not doc.get("name"):
            fallback_name = doc.get("full_name") or doc.get("username") or ""
            if fallback_name:
                patch["name"] = fallback_name
        if not doc.get("institutional_id"):
            fallback_id = doc.get("student_id") or doc.get("employee_id") or ""
            if fallback_id:
                patch["institutional_id"] = fallback_id
        raw_role = str(doc.get("role") or "student").strip().lower()
        norm_role = "admin" if "admin" in raw_role else (
            raw_role if raw_role in ("student", "faculty", "librarian", "admin") else "student"
        )
        if doc.get("role") != norm_role:
            patch["role"] = norm_role
        if "is_active" not in doc:
            patch["is_active"] = True
        if "session_version" not in doc:
            patch["session_version"] = int(doc.get("token_version") or 0)
        if patch:
            await db["users"].update_one({"_id": doc["_id"]}, {"$set": patch})
            updated += 1
    return {"users_migrated": updated}


async def m002_utc_timestamps(db: Any) -> Dict[str, int]:
    """DB2: Normalize legacy float or naive datetimes in tasks and decks to UTC-aware BSON datetime."""
    migrated = 0
    for coll_name in ("tasks", "decks"):
        docs = await db[coll_name].find({}).to_list(length=10000)
        for doc in docs:
            created = doc.get("created_at")
            if created is not None and (not isinstance(created, datetime) or created.tzinfo is None):
                await db[coll_name].update_one(
                    {"_id": doc["_id"]},
                    {"$set": {"created_at": _to_utc_datetime(created)}},
                )
                migrated += 1
    return {"timestamps_normalized": migrated}


async def m003_indexes_and_retention(db: Any) -> Dict[str, int]:
    """DB4, DB6, DB7: Drop redundant indexes, add catalog $text index, and configure TTL retention."""
    dropped = 0
    for coll_name, idx_name in (
        ("chat_history", "session_id_1_timestamp_1"),
        ("annotations", "user_id_1_book_id_1_created_at_1"),
    ):
        try:
            await db[coll_name].drop_index(idx_name)
            dropped += 1
        except Exception as exc:
            logger.debug("Redundant index %s.%s not present: %s", coll_name, idx_name, exc)

    # DB6: Full-text search index on catalog books
    try:
        await db["books"].create_index(
            [("title", "text"), ("display_author", "text"), ("subjects", "text"), ("description", "text")],
            name="idx_books_text_search",
            default_language="english",
        )
    except Exception as exc:
        logger.warning("Books text index notice: %s", exc)

    # DB7: Retention TTLs (Decision D5: telemetry 1 year, login_attempts 24h)
    try:
        await db["login_attempts"].create_index("updated_at", expireAfterSeconds=86400)
        await db["reading_telemetry"].create_index("recorded_at", expireAfterSeconds=365 * 86400)
    except Exception as exc:
        logger.warning("Retention TTL index notice: %s", exc)

    return {"redundant_indexes_dropped": dropped}


async def archive_school_year_attendance(db: Any, school_year: str, before_timestamp: float) -> int:
    """DB7: Archive attendance logs older than cutoff into attendance_archive_<SY> (FM-LIBS-009 safe)."""
    if db is None:
        return 0
    archive_name = f"attendance_archive_{school_year.replace('-', '_')}"
    docs = await db["attendance_logs"].find({"timestamp_in": {"$lt": float(before_timestamp)}}).to_list(length=50000)
    if not docs:
        return 0
    await db[archive_name].insert_many(docs)
    ids = [d["_id"] for d in docs]
    await db["attendance_logs"].delete_many({"_id": {"$in": ids}})
    return len(docs)


MIGRATIONS: List[Tuple[str, Callable[[Any], Awaitable[Dict[str, int]]]]] = [
    ("001_canonical_user_fields", m001_canonical_user_fields),
    ("002_utc_timestamps", m002_utc_timestamps),
    ("003_indexes_and_retention", m003_indexes_and_retention),
]


async def run_migrations(db: Any) -> List[str]:
    """Run all unapplied migrations in order and record them in ``schema_migrations``."""
    if db is None:
        return []
    ledger = db["schema_migrations"]
    try:
        await ledger.create_index("version", unique=True)
    except Exception as exc:
        logger.warning("schema_migrations index notice: %s", exc)

    applied_docs = await ledger.find({}, {"version": 1}).to_list(length=500)
    already_applied = {str(d.get("version")) for d in applied_docs if d.get("version")}
    newly_applied: List[str] = []

    for version, fn in MIGRATIONS:
        if version in already_applied:
            continue
        summary = await fn(db)
        await ledger.insert_one({
            "version": version,
            "applied_at": datetime.now(timezone.utc),
            "summary": summary,
        })
        newly_applied.append(version)
        logger.info("Applied DB migration %s: %s", version, summary)

    return newly_applied
