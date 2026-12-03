"""Security & DB hardening regression tests across uploads, CSV/JS escaping, RBAC, IDOR, and cache safety."""

import time
import unittest
from pathlib import Path
from types import SimpleNamespace

from core.database.repositories.attendance_repository import AttendanceRepository
from core.database.repositories.chat_repository import ChatRepository
from core.database.repositories.circulation_repository import CirculationRepository
from core.database.repositories.requisition_repository import RequisitionRepository
from core.database.repositories.user_repository import UserRepository
from core.utils.media_handler import validate_image
from core.utils.security_utils import safe_js_string, sanitize_csv_cell


class _MiniCollection:
    def __init__(self, docs=None):
        self.docs = [dict(d) for d in (docs or [])]

    async def find_one(self, query, _proj=None):
        for d in self.docs:
            if self._match(d, query):
                return dict(d)
        return None

    async def count_documents(self, query):
        return sum(1 for d in self.docs if self._match(d, query))

    async def update_one(self, query, update):
        for d in self.docs:
            if self._match(d, query):
                d.update(update.get("$set", {}))
                for k, inc in update.get("$inc", {}).items():
                    d[k] = int(d.get(k, 0)) + inc
                return SimpleNamespace(matched_count=1, modified_count=1)
        return SimpleNamespace(matched_count=0, modified_count=0)

    async def delete_one(self, query):
        for i, d in enumerate(self.docs):
            if self._match(d, query):
                self.docs.pop(i)
                return SimpleNamespace(deleted_count=1)
        return SimpleNamespace(deleted_count=0)

    async def delete_many(self, query):
        before = len(self.docs)
        self.docs = [d for d in self.docs if not self._match(d, query)]
        return SimpleNamespace(deleted_count=before - len(self.docs))

    @staticmethod
    def _match(doc, query):
        for k, v in query.items():
            if k == "$or":
                if not any(_MiniCollection._match(doc, sub) for sub in v):
                    return False
                continue
            val = doc.get(k)
            if isinstance(v, dict):
                if "$ne" in v and val == v["$ne"]:
                    return False
                if "$exists" in v and ((k in doc) != bool(v["$exists"])):
                    return False
            elif val != v:
                return False
        return True


class TestSystemHardening(unittest.IsolatedAsyncioTestCase):
    def test_image_magic_bytes_block_disguised_html_or_scripts(self):
        ok_fake, msg, _ = validate_image("evil.jpg", b"<html><script>alert(1)</script></html>", 1024 * 1024)
        self.assertFalse(ok_fake)
        self.assertIn("valid JPEG, PNG, or WebP", msg)

        ok_jpeg, _, _ = validate_image("good.jpg", b"\xff\xd8\xff\xe0" + b"\x00" * 16, 1024 * 1024)
        ok_png, _, _ = validate_image("good.png", b"\x89PNG\r\n\x1a\n" + b"\x00" * 16, 1024 * 1024)
        ok_webp, _, _ = validate_image("good.webp", b"RIFF\x00\x00\x00\x00WEBP" + b"\x00" * 8, 1024 * 1024)
        self.assertTrue(ok_jpeg and ok_png and ok_webp)

    def test_csv_formula_injection_and_js_escaping(self):
        self.assertEqual(sanitize_csv_cell("=CMD|' /C calc'!A0"), "'=CMD|' /C calc'!A0")
        self.assertEqual(sanitize_csv_cell("+1+1"), "'+1+1")
        self.assertEqual(sanitize_csv_cell("@SUM(A1)"), "'@SUM(A1)")
        self.assertEqual(sanitize_csv_cell("Normal Book Title"), "Normal Book Title")

        req_csv = RequisitionRepository().generate_fmlibs002_csv([
            {"id": "1", "book_title": "=HYPERLINK(\"http://evil\")", "author": "X", "faculty_name": "@admin"}
        ])
        self.assertIn("'=HYPERLINK", req_csv)
        self.assertIn("'@admin", req_csv)

        att_csv = AttendanceRepository().generate_fmlibs009_csv([
            {"date_str": "2026-12-03", "name": "=1+1", "remarks": "+evil"}
        ])
        self.assertIn("'=1+1", att_csv)
        self.assertIn("'+evil", att_csv)

        js = safe_js_string("a'b\"c</script>\u2028\u2029")
        self.assertNotIn("</script>", js)
        self.assertNotIn("\u2028", js)
        self.assertNotIn("\u2029", js)

    def test_rag_pipeline_no_longer_uses_pickle(self):
        src = (Path(__file__).resolve().parents[1] / "core" / "ai_engine" / "rag_pipeline.py").read_text(encoding="utf-8")
        self.assertNotIn("pickle.load", src)
        self.assertNotIn("pickle.dump", src)

    async def test_chat_delete_enforces_owner_check(self):
        chats = _MiniCollection([{"id": "sess-1", "user_id": "owner-1"}])
        hist = _MiniCollection([{"session_id": "sess-1", "content": "secret"}])
        repo = ChatRepository()
        repo.set_db({"chats": chats, "chat_history": hist})

        denied = await repo.delete_chat_session("sess-1", user_id="attacker-2")
        self.assertFalse(denied)
        self.assertEqual(len(chats.docs), 1)
        self.assertEqual(len(hist.docs), 1)

        allowed = await repo.delete_chat_session("sess-1", user_id="owner-1")
        self.assertTrue(allowed)
        self.assertEqual(len(chats.docs), 0)
        self.assertEqual(len(hist.docs), 0)

    async def test_circulation_renew_blocks_idor_and_overdue_bypass(self):
        loans = _MiniCollection([
            {"_id": 1, "id": "L1", "user_id": "stu-1", "status": "active", "due_date": time.time() + 86400, "renewal_count": 0},
            {"_id": 2, "id": "L2", "user_id": "stu-1", "status": "active", "due_date": time.time() - 3600, "renewal_count": 0},
        ])
        repo = CirculationRepository()
        repo.set_db({"book_loans": loans})

        idor = await repo.renew_loan("L1", extension_days=7, user_id="stu-other")
        self.assertFalse(idor["success"])
        self.assertIn("Unauthorized", idor["error"])

        overdue = await repo.renew_loan("L2", extension_days=7, user_id="stu-1")
        self.assertFalse(overdue["success"])
        self.assertIn("Overdue", overdue["error"])

        ok = await repo.renew_loan("L1", extension_days=7, user_id="stu-1")
        self.assertTrue(ok["success"])

    async def test_user_repo_protects_last_active_admin_and_validates_roles(self):
        users = _MiniCollection([
            {"id": "adm-1", "role": "admin", "is_active": True, "session_version": 0},
            {"id": "stu-1", "role": "student", "is_active": True, "session_version": 0},
        ])
        repo = UserRepository()
        repo.set_db({
            "users": users,
            "tasks": _MiniCollection(),
            "reading_progress": _MiniCollection(),
            "user_favorites": _MiniCollection(),
            "annotations": _MiniCollection(),
            "chats": _MiniCollection(),
        })

        self.assertFalse(await repo.update_user_role("stu-1", "superhacker"))
        self.assertFalse(await repo.update_user_role("adm-1", "student"))
        self.assertFalse(await repo.set_user_active("adm-1", False))
        self.assertFalse(await repo.delete_user_by_id("adm-1"))
        self.assertTrue(await repo.update_user_role("stu-1", "faculty"))

    async def test_requisition_update_status_rejects_invalid_status(self):
        reqs = _MiniCollection([{"id": "r1", "status": "Pending Review"}])
        repo = RequisitionRepository()
        repo.set_db({"faculty_requisitions": reqs})
        self.assertFalse(await repo.update_status("r1", "HackedStatus"))
        self.assertTrue(await repo.update_status("r1", "Approved", admin_notes="Looks good"))


if __name__ == "__main__":
    unittest.main()
