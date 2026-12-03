"""Permanent, append-only MongoDB mirror for user session & unique-page activity history."""

from __future__ import annotations

import logging
import time
from typing import Any, Dict, List

from core.database.repositories.base_repository import BaseRepository

logger = logging.getLogger("TELEMETRY_REPOSITORY")


class TelemetryRepository(BaseRepository):
    """
    Durable MongoDB backup & auto-heal store (`user_activity_history`).
    Uses monotonic `$max` / `$addToSet` updates — never deletes historical records.
    """

    COLLECTION = "user_activity_history"

    async def mirror_daily_rows(
        self,
        *,
        user_id: str,
        account_key: str,
        daily_rows: List[Dict[str, Any]],
    ) -> int:
        """Monotonically upserts daily session & unique-page counts into MongoDB."""
        if self.db is None or not daily_rows:
            return 0
        key = (account_key or str(user_id)).strip().lower()
        if not key:
            return 0
        synced = 0
        now = time.time()
        col = self.db[self.COLLECTION]
        for row in daily_rows:
            date_str = str(row.get("date") or row.get("activity_date") or "").strip()
            if not date_str:
                continue
            sessions = max(0, int(row.get("sessions", row.get("login_count", 0)) or 0))
            pages = max(0, int(row.get("unique_pages_viewed", row.get("pages", 0)) or 0))
            books = max(0, int(row.get("books_touched", 0) or 0))
            last_seen = str(row.get("last_seen_at") or "")
            viewed_refs = [str(v) for v in (row.get("viewed_page_refs") or []) if v]
            update_doc: Dict[str, Any] = {
                "$setOnInsert": {
                    "account_key": key,
                    "activity_date": date_str,
                    "created_at": now,
                },
                "$addToSet": {
                    "user_ids": str(user_id),
                    **({"viewed_page_refs": {"$each": viewed_refs}} if viewed_refs else {}),
                },
                "$max": {
                    "login_count": sessions,
                    "pages_read": pages,
                    "books_touched": books,
                    "updated_at": now,
                },
                "$set": {"last_seen_at": last_seen} if last_seen else {"updated_at": now},
            }
            try:
                await col.update_one(
                    {"account_key": key, "activity_date": date_str},
                    update_doc,
                    upsert=True,
                )
                synced += 1
            except Exception as exc:
                logger.debug("Mongo telemetry mirror error on %s: %s", date_str, exc)
        return synced

    async def fetch_history(self, *, user_id: str, account_key: str = "") -> List[Dict[str, Any]]:
        """Loads all durable daily records for auto-healing a wiped or migrated SQLite DB."""
        if self.db is None:
            return []
        key = (account_key or "").strip().lower()
        clauses: List[Dict[str, Any]] = []
        if key:
            clauses.append({"account_key": key})
        if user_id:
            clauses.append({"user_ids": str(user_id)})
        if not clauses:
            return []
        try:
            query = {"$or": clauses} if len(clauses) > 1 else clauses[0]
            docs = await self.db[self.COLLECTION].find(query).sort("activity_date", 1).to_list(length=5000)
            return self.clean_docs(docs)
        except Exception as exc:
            logger.debug("Mongo telemetry fetch error: %s", exc)
            return []
