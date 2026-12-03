"""Durability & tamper-resistance tests for append-only telemetry storage and auto-heal."""

import datetime
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core.services.user_telemetry import UserTelemetryEngine


class TestTelemetryDurability(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db_path = Path(self.tmp.name) / "telemetry.db"
        self.engine = UserTelemetryEngine(self.db_path)

    def test_append_only_triggers_block_deletes_and_counter_shrinks(self):
        self.engine.record_session_login("u-1", debounce_minutes=0, account_key="ana@nemsu.edu.ph")
        self.engine.record_session_login("u-1", debounce_minutes=0, account_key="ana@nemsu.edu.ph")
        self.engine.record_viewed_pages("u-1", "book-1", 50, [1, 2, 3], account_key="ana@nemsu.edu.ph")

        with self.assertRaises(sqlite3.IntegrityError):
            with self.engine._connect() as conn:
                conn.execute("DELETE FROM user_daily_telemetry WHERE user_id = ?", ("u-1",))

        with self.assertRaises(sqlite3.IntegrityError):
            with self.engine._connect() as conn:
                conn.execute("DELETE FROM user_viewed_pages WHERE user_id = ?", ("u-1",))

        with self.assertRaises(sqlite3.IntegrityError):
            with self.engine._connect() as conn:
                conn.execute("DELETE FROM user_session_events WHERE user_id = ?", ("u-1",))

        with self.assertRaises(sqlite3.IntegrityError):
            with self.engine._connect() as conn:
                conn.execute("UPDATE user_daily_telemetry SET login_count = 1 WHERE user_id = ?", ("u-1",))

        with self.assertRaises(sqlite3.IntegrityError):
            with self.engine._connect() as conn:
                conn.execute("UPDATE user_session_events SET source = 'tampered' WHERE user_id = ?", ("u-1",))

    def test_account_key_preserves_history_across_uuid_rotation(self):
        with patch.object(UserTelemetryEngine, "_local_today", return_value=datetime.date(2026, 10, 15)):
            self.engine.record_session_login("old-uuid", debounce_minutes=0, account_key="kieser@nemsu.edu.ph")
            self.engine.record_viewed_pages("old-uuid", "book-a", 100, [1, 2, 3], account_key="kieser@nemsu.edu.ph")

        with patch.object(UserTelemetryEngine, "_local_today", return_value=datetime.date(2026, 12, 3)):
            self.engine.record_session_login("new-uuid", debounce_minutes=0, account_key="kieser@nemsu.edu.ph")
            self.engine.record_viewed_pages("new-uuid", "book-b", 100, [10, 11], account_key="kieser@nemsu.edu.ph")
            data = self.engine.get_accurate_profile_analytics(
                "new-uuid", year=2026, account_key="kieser@nemsu.edu.ph"
            )

        self.assertGreaterEqual(data["active_days_year"], 2)
        self.assertGreaterEqual(data["total_logins_year"], 2)
        self.assertEqual(data["total_pages_year"], 5)

    def test_mirror_payload_hydrates_fresh_sqlite_after_file_loss(self):
        with patch.object(UserTelemetryEngine, "_local_today", return_value=datetime.date(2026, 10, 20)):
            self.engine.record_session_login("u-1", debounce_minutes=0, account_key="ana@nemsu.edu.ph")
            self.engine.record_viewed_pages("u-1", "book-x", 200, [4, 5, 6], account_key="ana@nemsu.edu.ph")

        mirror_rows = self.engine.build_mirror_payload("u-1", account_key="ana@nemsu.edu.ph")
        self.assertTrue(len(mirror_rows) >= 1)

        # Simulate complete SQLite loss -> brand new empty DB
        fresh_engine = UserTelemetryEngine(Path(self.tmp.name) / "fresh.db")
        mongo_shaped = [
            {
                "activity_date": r["date"],
                "login_count": r["sessions"],
                "books_touched": r["books_touched"],
                "last_seen_at": r["last_seen_at"],
                "viewed_page_refs": r["viewed_page_refs"],
            }
            for r in mirror_rows
        ]
        restored = fresh_engine.hydrate_from_mongo_records("u-1", "ana@nemsu.edu.ph", mongo_shaped)
        self.assertGreaterEqual(restored, 1)

        with patch.object(UserTelemetryEngine, "_local_today", return_value=datetime.date(2026, 12, 3)):
            data = fresh_engine.get_accurate_profile_analytics("u-1", year=2026, account_key="ana@nemsu.edu.ph")
        self.assertEqual(data["total_pages_year"], 3)
        self.assertGreaterEqual(data["total_logins_year"], 1)

        exported = fresh_engine.export_user_history("u-1", account_key="ana@nemsu.edu.ph")
        self.assertEqual(exported["total_unique_pages_viewed"], 3)
        self.assertGreaterEqual(exported["total_sessions"], 1)


if __name__ == "__main__":
    unittest.main()
