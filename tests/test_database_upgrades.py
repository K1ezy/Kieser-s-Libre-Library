import asyncio
from datetime import datetime, timezone
from pathlib import Path
import tempfile
import unittest

from pydantic import ValidationError

from core.database.migrations import archive_school_year_attendance, run_migrations
from core.database.models import UserAccount
from core.database.repositories.circulation_repository import CirculationRepository
from tools.backup import create_backup, restore_backup


class _FakeCursor:
    def __init__(self, docs):
        self._docs = list(docs)

    def sort(self, *_args, **_kwargs):
        return self

    def skip(self, n):
        self._docs = self._docs[n:]
        return self

    def limit(self, n):
        self._docs = self._docs[:n]
        return self

    async def to_list(self, length=None):
        return list(self._docs[:length] if length is not None else self._docs)


class _FakeCollection:
    def __init__(self, initial=None):
        self.docs = [dict(d) for d in (initial or [])]
        self.indexes = []
        self.dropped_indexes = []

    def _matches(self, doc, query):
        for k, v in query.items():
            if k == "$or":
                if not any(self._matches(doc, sub) for sub in v):
                    return False
                continue
            val = doc.get(k)
            if isinstance(v, dict):
                if "$in" in v and val not in v["$in"]:
                    return False
                if "$lt" in v and not (val is not None and val < v["$lt"]):
                    return False
            elif val != v:
                return False
        return True

    def find(self, query=None, *_args, **_kwargs):
        q = query or {}
        return _FakeCursor([dict(d) for d in self.docs if self._matches(d, q)])

    async def find_one(self, query=None, *_args, **_kwargs):
        q = query or {}
        for d in self.docs:
            if self._matches(d, q):
                return dict(d)
        return None

    async def count_documents(self, query=None):
        q = query or {}
        return sum(1 for d in self.docs if self._matches(d, q))

    async def insert_one(self, doc):
        d = dict(doc)
        d.setdefault("_id", f"oid-{len(self.docs) + 1}")
        self.docs.append(d)
        return type("Res", (), {"inserted_id": d["_id"]})()

    async def insert_many(self, docs):
        for d in docs:
            await self.insert_one(d)

    async def update_one(self, query, update, upsert=False):
        for d in self.docs:
            if self._matches(d, query):
                if "$set" in update:
                    d.update(update["$set"])
                return type("Res", (), {"matched_count": 1, "modified_count": 1})()
        if upsert and "$set" in update:
            await self.insert_one({**query, **update["$set"]})
        return type("Res", (), {"matched_count": 0, "modified_count": 0})()

    async def delete_many(self, query):
        before = len(self.docs)
        self.docs = [d for d in self.docs if not self._matches(d, query)]
        return type("Res", (), {"deleted_count": before - len(self.docs)})()

    async def create_index(self, keys, **kwargs):
        self.indexes.append((keys, kwargs))
        return kwargs.get("name", str(keys))

    async def drop_index(self, name):
        self.dropped_indexes.append(name)


class _FakeDB:
    def __init__(self):
        self.collections = {}

    def __getitem__(self, name):
        if name not in self.collections:
            self.collections[name] = _FakeCollection()
        return self.collections[name]

    async def list_collection_names(self):
        return list(self.collections.keys())


class TestDatabaseUpgrades(unittest.IsolatedAsyncioTestCase):
    async def test_migrations_backfill_legacy_docs_and_are_idempotent(self):
        db = _FakeDB()
        await db["users"].insert_one({
            "_id": "u1",
            "id": "u1",
            "username": "legacy_user",
            "password_hash": "$2b$12$fakehash",
            "full_name": "Legacy Student",
            "student_id": "23-00007",
            "role": "Student",
        })
        await db["tasks"].insert_one({
            "_id": "t1",
            "id": "t1",
            "title": "Read Ch 1",
            "created_at": 1_700_000_000.0,
        })
        await db["tasks"].insert_one({
            "_id": "t2",
            "id": "t2",
            "title": "Read Ch 2",
            "created_at": datetime(2025, 1, 1, 12, 0, 0),
        })

        first_run = await run_migrations(db)
        self.assertEqual(len(first_run), 3)

        # Running migrations a second time is a complete no-op (DB4 Verify)
        second_run = await run_migrations(db)
        self.assertEqual(second_run, [])

        # DB1 canonical user fields
        user = await db["users"].find_one({"id": "u1"})
        self.assertEqual(user["hashed_password"], "$2b$12$fakehash")
        self.assertEqual(user["name"], "Legacy Student")
        self.assertEqual(user["institutional_id"], "23-00007")
        self.assertEqual(user["role"], "student")
        self.assertTrue(user["is_active"])

        # DB2 UTC-aware datetime sorting works across legacy float & naive docs
        tasks = await db["tasks"].find({}).to_list(length=10)
        for t in tasks:
            self.assertIsInstance(t["created_at"], datetime)
            self.assertEqual(t["created_at"].tzinfo, timezone.utc)
        tasks.sort(key=lambda item: item["created_at"])
        self.assertEqual([t["id"] for t in tasks], ["t1", "t2"])

        # DB4 redundant indexes dropped & DB6 $text index + DB7 TTL indexes created
        self.assertIn("session_id_1_timestamp_1", db["chat_history"].dropped_indexes)
        self.assertIn("user_id_1_book_id_1_created_at_1", db["annotations"].dropped_indexes)
        self.assertTrue(any(kwargs.get("name") == "idx_books_text_search" for _, kwargs in db["books"].indexes))
        self.assertTrue(any(kwargs.get("expireAfterSeconds") == 365 * 86400 for _, kwargs in db["reading_telemetry"].indexes))

    def test_user_account_model_normalizes_and_rejects_invalid_roles(self):
        acc = UserAccount(username="alice", role="Student")  # type: ignore[arg-type]
        self.assertEqual(acc.role, "student")
        with self.assertRaises(ValidationError):
            UserAccount(username="mallory", role="superadmin")  # type: ignore[arg-type]

    async def test_concurrent_checkouts_never_exceed_student_quota_db5(self):
        db = _FakeDB()
        await db["users"].insert_one({"id": "s1", "username": "student1", "role": "student"})
        for idx in range(8):
            await db["books"].insert_one({"id": f"b{idx}", "title": f"Book {idx}"})

        repo = CirculationRepository(db)  # type: ignore[arg-type]
        results = await asyncio.gather(*(repo.borrow_book("s1", f"b{idx}") for idx in range(8)))
        succeeded = [r for r in results if r.get("success")]
        self.assertEqual(len(succeeded), 3)  # Student max_active_loans == 3
        self.assertEqual(await db["book_loans"].count_documents({"user_id": "s1", "status": "active"}), 3)

    async def test_attendance_archive_preserves_records_db7(self):
        db = _FakeDB()
        await db["attendance_logs"].insert_one({"_id": "a1", "timestamp_in": 100.0, "name": "Old"})
        await db["attendance_logs"].insert_one({"_id": "a2", "timestamp_in": 500.0, "name": "New"})
        moved = await archive_school_year_attendance(db, "2025-2026", before_timestamp=200.0)
        self.assertEqual(moved, 1)
        self.assertEqual(await db["attendance_logs"].count_documents({}), 1)
        self.assertEqual(await db["attendance_archive_2025_2026"].count_documents({}), 1)

    async def test_backup_and_restore_into_empty_db_db8(self):
        source_db = _FakeDB()
        await source_db["books"].insert_one({"id": "book-1", "title": "Algorithms"})
        await source_db["users"].insert_one({"id": "u-1", "username": "admin", "role": "admin"})

        with tempfile.TemporaryDirectory() as tmp:
            backup_path = await create_backup(source_db, Path(tmp), include_files=False)
            self.assertTrue((backup_path / "manifest.json").exists())

            empty_db = _FakeDB()
            restored = await restore_backup(empty_db, backup_path, restore_files=False)
            self.assertEqual(restored.get("books"), 1)
            self.assertEqual(restored.get("users"), 1)
            restored_book = await empty_db["books"].find_one({"id": "book-1"})
            self.assertEqual(restored_book["title"], "Algorithms")


if __name__ == "__main__":
    unittest.main()
