import asyncio
import json
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

from motor.motor_asyncio import AsyncIOMotorClient

from core.config import settings
from core.database.mongo_manager import MongoManager
from tools.backup import create_backup
from tools.bootstrap_admin import bootstrap_admin
from tools.reset_dev_data import PROTECTED_COLLECTIONS, RESET_COLLECTIONS


class TestResetAndBootstrap(unittest.TestCase):
    """
    Validates controlled dev-reset safeguards, reproducible backup manifests,
    and admin bootstrap against a disposable MongoDB database (fresh-checkout safe).
    """

    def test_reset_allowlist_and_protections(self):
        """Verifies that protected collections (books, vectors) are never in RESET_COLLECTIONS."""
        for protected in PROTECTED_COLLECTIONS:
            self.assertNotIn(
                protected,
                RESET_COLLECTIONS,
                f"Collection '{protected}' must NEVER be in RESET_COLLECTIONS!",
            )

        self.assertIn("users", RESET_COLLECTIONS)
        self.assertIn("chat_history", RESET_COLLECTIONS)
        self.assertIn("reading_progress", RESET_COLLECTIONS)

    def test_backup_manifest_integrity(self):
        """Generates a fresh backup in a temporary directory and verifies manifest + JSON payload."""
        class FakeCursor:
            def __init__(self, docs):
                self._docs = docs

            async def to_list(self, length=None):
                return list(self._docs)

        class FakeCollection:
            def __init__(self, docs):
                self._docs = docs

            def find(self, query=None):
                return FakeCursor(self._docs)

        class FakeDB:
            def __init__(self, data):
                self._data = data

            async def list_collection_names(self):
                return list(self._data.keys())

            def __getitem__(self, name):
                return FakeCollection(self._data.get(name, []))

        sample_db = FakeDB(
            {
                "books": [{"id": "b-1", "title": "Algorithms"}, {"id": "b-2", "title": "Systems"}],
                "users": [{"id": "u-1", "username": "admin", "role": "admin"}],
            }
        )

        with tempfile.TemporaryDirectory() as tmp:
            out_dir = asyncio.run(create_backup(sample_db, Path(tmp), include_files=False))
            manifest_file = out_dir / "manifest.json"
            self.assertTrue(manifest_file.exists(), "Backup must contain manifest.json")

            manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
            self.assertIn("collections", manifest)
            self.assertEqual(manifest["collections"]["books"], 2)
            self.assertEqual(manifest["collections"]["users"], 1)
            self.assertTrue((out_dir / "mongo" / "books.json").exists())
            self.assertTrue((out_dir / "mongo" / "users.json").exists())

    def test_bootstrap_admin_validation(self):
        """Verifies input validation on the bootstrap utility."""
        loop = asyncio.new_event_loop()
        try:
            self.assertFalse(loop.run_until_complete(bootstrap_admin("ab", "admin@nemsu.edu.ph", "ValidPass123!")))
            self.assertFalse(loop.run_until_complete(bootstrap_admin("admin_test", "not-an-email", "ValidPass123!")))
            self.assertFalse(loop.run_until_complete(bootstrap_admin("admin_test", "admin@nemsu.edu.ph", "short")))
        finally:
            loop.close()

    def test_database_preservation_and_bootstrapped_admin(self):
        """Verifies bootstrapping an admin on a disposable MongoDB database without touching live data."""
        disposable_db_name = f"libre_test_bootstrap_{uuid.uuid4().hex[:8]}"

        async def verify_on_disposable_db():
            client = AsyncIOMotorClient(settings.MONGO_URI, serverSelectionTimeoutMS=2000)
            try:
                await client.admin.command("ping")
            except Exception:
                client.close()
                self.skipTest("MongoDB not available")
                return

            mgr = MongoManager()
            try:
                with patch.object(settings, "DB_NAME", disposable_db_name), \
                     patch("tools.bootstrap_admin.mongo_db", mgr):
                    await mgr.initialize()
                    assert mgr.db is not None
                    await mgr.db["books"].insert_one({"id": "sample-book-1", "title": "Seed Catalog Book"})

                    ok = await bootstrap_admin("admin_boot", "admin@nemsu.edu.ph", "StrongPass123!")
                    self.assertTrue(ok)

                    self.assertEqual(await mgr.db["books"].count_documents({}), 1)
                    admin_users = await mgr.get_users_by_identifier("admin_boot")
                    self.assertEqual(len(admin_users), 1)
                    admin_user = admin_users[0]
                    self.assertEqual(admin_user.get("role"), "admin")
                    self.assertEqual(admin_user.get("email"), "admin@nemsu.edu.ph")
                    self.assertRegex(str(admin_user.get("hashed_password") or ""), r"^\$2[aby]\$\d{2}\$")
            finally:
                await mgr.close()
                await client.drop_database(disposable_db_name)
                client.close()

        asyncio.run(verify_on_disposable_db())


if __name__ == "__main__":
    unittest.main()
