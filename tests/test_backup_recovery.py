"""End-to-end backup & empty-installation recovery tests (MongoDB + files + private IDs + uploads + SQLite telemetry)."""

import datetime
import json
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

from motor.motor_asyncio import AsyncIOMotorClient

from core.config import settings
from core.services.user_telemetry import UserTelemetryEngine
from tools.backup import BACKUP_COLLECTIONS, create_backup, restore_backup


class TestBackupAndEmptyInstallRecovery(unittest.IsolatedAsyncioTestCase):
    async def test_full_backup_and_restore_into_empty_installation(self):
        client = AsyncIOMotorClient(settings.MONGO_URI, serverSelectionTimeoutMS=2000)
        try:
            await client.admin.command("ping")
        except Exception:
            client.close()
            self.skipTest("MongoDB not available")
            return

        src_name = f"libre_test_bkp_src_{uuid.uuid4().hex[:8]}"
        dst_name = f"libre_test_bkp_dst_{uuid.uuid4().hex[:8]}"
        src_db = client[src_name]
        dst_db = client[dst_name]

        try:
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                src_files = {
                    "books": root / "src" / "books",
                    "chroma_db": root / "src" / "chroma_db",
                    "user_ids": root / "src" / "user_ids",
                    "profile_uploads": root / "src" / "uploads",
                }
                for d in src_files.values():
                    d.mkdir(parents=True, exist_ok=True)

                (src_files["books"] / "sample.pdf").write_bytes(b"%PDF-1.4\n%sample\n")
                (src_files["chroma_db"] / "index.meta").write_text("chroma-ok", encoding="utf-8")
                (src_files["user_ids"] / "u1_front.png").write_bytes(b"\x89PNG\r\n\x1a\nfront-id")
                (src_files["profile_uploads"] / "avatar_u1.jpg").write_bytes(b"\xff\xd8\xff\xe0avatar")

                src_telem_path = root / "src" / "user_telemetry.db"
                src_telem = UserTelemetryEngine(src_telem_path)
                with patch.object(UserTelemetryEngine, "_local_today", return_value=datetime.date(2026, 11, 15)):
                    src_telem.record_session_login("u-1", debounce_minutes=0, account_key="student@nemsu.edu.ph")
                    src_telem.record_viewed_pages("u-1", "book-1", 120, [1, 2, 3, 4], account_key="student@nemsu.edu.ph")

                # Seed MongoDB collections (books, accounts, attendance, activity mirror)
                await src_db["books"].insert_one({"id": "book-1", "title": "Distributed Systems"})
                await src_db["users"].insert_one({"id": "u-1", "username": "StudentOne", "email": "student@nemsu.edu.ph", "role": "student"})
                await src_db["attendance_logs"].insert_one({"id": "att-1", "user_id": "u-1", "student_id": "23-00127", "status": "Checked In"})
                await src_db["user_activity_history"].insert_one({
                    "account_key": "student@nemsu.edu.ph",
                    "activity_date": "2026-11-15",
                    "login_count": 1,
                    "viewed_page_refs": ["book-1:1", "book-1:2", "book-1:3", "book-1:4"],
                })

                # 1. Create full backup
                self.assertIn("user_activity_history", BACKUP_COLLECTIONS)
                backup_dir = await create_backup(
                    src_db,
                    root / "backups",
                    include_files=True,
                    file_targets=src_files,
                    telemetry_db_path=src_telem_path,
                )
                manifest = json.loads((backup_dir / "manifest.json").read_text(encoding="utf-8"))
                self.assertIn("user_ids", manifest["files"])
                self.assertIn("profile_uploads", manifest["files"])
                self.assertIn("telemetry_sqlite", manifest["files"])
                self.assertEqual(manifest["collections"]["user_activity_history"], 1)

                # 2. Restore into a completely empty installation (fresh DB + fresh directories)
                dst_files = {
                    "books": root / "dst" / "books",
                    "chroma_db": root / "dst" / "chroma_db",
                    "user_ids": root / "dst" / "user_ids",
                    "profile_uploads": root / "dst" / "uploads",
                }
                dst_telem_path = root / "dst" / "user_telemetry.db"

                restored = await restore_backup(
                    dst_db,
                    backup_dir,
                    restore_files=True,
                    file_targets=dst_files,
                    telemetry_db_path=dst_telem_path,
                )
                self.assertEqual(restored["books"], 1)
                self.assertEqual(restored["users"], 1)
                self.assertEqual(restored["attendance_logs"], 1)
                self.assertEqual(restored["user_activity_history"], 1)

                # Verify MongoDB records survived intact
                self.assertEqual((await dst_db["books"].find_one({"id": "book-1"}))["title"], "Distributed Systems")
                self.assertEqual((await dst_db["users"].find_one({"id": "u-1"}))["username"], "StudentOne")
                self.assertEqual((await dst_db["attendance_logs"].find_one({"id": "att-1"}))["student_id"], "23-00127")
                self.assertEqual((await dst_db["user_activity_history"].find_one({"account_key": "student@nemsu.edu.ph"}))["login_count"], 1)

                # Verify files, private IDs, profile uploads, and SQLite telemetry survived intact
                self.assertEqual((dst_files["books"] / "sample.pdf").read_bytes(), b"%PDF-1.4\n%sample\n")
                self.assertEqual((dst_files["user_ids"] / "u1_front.png").read_bytes(), b"\x89PNG\r\n\x1a\nfront-id")
                self.assertEqual((dst_files["profile_uploads"] / "avatar_u1.jpg").read_bytes(), b"\xff\xd8\xff\xe0avatar")

                restored_telem = UserTelemetryEngine(dst_telem_path)
                with patch.object(UserTelemetryEngine, "_local_today", return_value=datetime.date(2026, 12, 4)):
                    analytics = restored_telem.get_accurate_profile_analytics("u-1", year=2026, account_key="student@nemsu.edu.ph")
                self.assertEqual(analytics["total_logins_year"], 1)
                self.assertEqual(analytics["total_pages_year"], 4)

                # 3. Verify corrupt backup fails safely WITHOUT deleting existing target data
                corrupt_dir = root / "corrupt_backup"
                (corrupt_dir / "mongo").mkdir(parents=True, exist_ok=True)
                (corrupt_dir / "mongo" / "books.json").write_text("{NOT VALID JSON", encoding="utf-8")
                with self.assertRaises(ValueError):
                    await restore_backup(dst_db, corrupt_dir, restore_files=False)
                self.assertEqual(await dst_db["books"].count_documents({}), 1, "Failed restore must not wipe live books")
        finally:
            await client.drop_database(src_name)
            await client.drop_database(dst_name)
            client.close()


if __name__ == "__main__":
    unittest.main()
