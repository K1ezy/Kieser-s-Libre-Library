"""Unit tests for Student Book Requests & Faculty Requisitions (Q1–Q9)."""

import re
import unittest
from types import SimpleNamespace

from core.database.repositories.requisition_repository import RequisitionRepository


class _FakeCursor:
    def __init__(self, docs):
        self._docs = list(docs)

    def sort(self, spec, direction=None):
        if isinstance(spec, str):
            pairs = [(spec, direction or 1)]
        else:
            pairs = list(spec)
        for field, order in reversed(pairs):
            self._docs.sort(key=lambda d: d.get(field, 0) or 0, reverse=(order < 0))
        return self

    def limit(self, n):
        self._docs = self._docs[:n]
        return self

    async def to_list(self, length=None):
        return [dict(d) for d in (self._docs[:length] if length else self._docs)]


def _matches(doc, query):
    for k, v in query.items():
        if k == "$or":
            if not any(_matches(doc, sub) for sub in v):
                return False
            continue
        val = doc.get(k)
        if isinstance(v, dict):
            if "$regex" in v:
                flags = re.IGNORECASE if "i" in v.get("$options", "") else 0
                if not re.search(v["$regex"], str(val or ""), flags):
                    return False
            if "$ne" in v and val == v["$ne"]:
                return False
            if "$exists" in v and ((k in doc) != bool(v["$exists"])):
                return False
        elif val != v:
            return False
    return True


class _FakeCollection:
    def __init__(self, initial=None):
        self.docs = [dict(d) for d in (initial or [])]

    async def insert_one(self, doc):
        self.docs.append(dict(doc))
        return SimpleNamespace(inserted_id=doc.get("id"))

    async def find_one(self, query):
        for d in self.docs:
            if _matches(d, query):
                return dict(d)
        return None

    def find(self, query=None, _projection=None):
        q = query or {}
        return _FakeCursor([dict(d) for d in self.docs if _matches(d, q)])

    async def count_documents(self, query):
        return sum(1 for d in self.docs if _matches(d, query))

    async def update_one(self, query, update):
        for d in self.docs:
            if _matches(d, query):
                d.update(update.get("$set", {}))
                return SimpleNamespace(matched_count=1, modified_count=1)
        return SimpleNamespace(matched_count=0, modified_count=0)

    async def delete_one(self, query):
        for i, d in enumerate(self.docs):
            if _matches(d, query):
                self.docs.pop(i)
                return SimpleNamespace(deleted_count=1)
        return SimpleNamespace(deleted_count=0)


class TestStudentBookRequests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.reqs_col = _FakeCollection()
        self.books_col = _FakeCollection([
            {"id": "book-algo-1", "title": "Introduction to Algorithms", "display_author": "CLRS", "file_type": "PDF"},
        ])
        self.repo = RequisitionRepository()
        self.repo.set_db({"faculty_requisitions": self.reqs_col, "books": self.books_col})

    async def test_student_request_quota_and_withdraw_restores_slot(self):
        created_ids = []
        for i in range(5):
            res = await self.repo.create_requisition(
                faculty_id="stu-1",
                faculty_name="Ana Cruz",
                email="ana@nemsu.edu.ph",
                department="BSCS",
                book_title=f"Book {i}",
                author="Author",
                requester_role="student",
                requested_format="Online / Digital",
            )
            self.assertTrue(res["success"])
            self.assertEqual(res["requisition"]["requester_role"], "student")
            self.assertEqual(res["requisition"]["requested_format"], "Online / Digital")
            self.assertEqual(res["requisition"]["upvote_count"], 1)
            created_ids.append(res["requisition"]["id"])

        # 6th pending request blocked by 5-request student cap
        sixth = await self.repo.create_requisition(
            faculty_id="stu-1",
            faculty_name="Ana Cruz",
            email="ana@nemsu.edu.ph",
            department="BSCS",
            book_title="Book 6",
            author="Author",
            requester_role="student",
            requested_format="Physical Copy",
        )
        self.assertFalse(sixth["success"])
        self.assertIn("5 pending requests", sixth["error"])

        # Another student cannot withdraw stu-1's request
        bad_cancel = await self.repo.cancel_requisition(created_ids[0], "stu-2")
        self.assertFalse(bad_cancel["success"])

        # Owner withdraws one -> frees a quota slot
        ok_cancel = await self.repo.cancel_requisition(created_ids[0], "stu-1")
        self.assertTrue(ok_cancel["success"])

        retry = await self.repo.create_requisition(
            faculty_id="stu-1",
            faculty_name="Ana Cruz",
            email="ana@nemsu.edu.ph",
            department="BSCS",
            book_title="Book 6",
            author="Author",
            requester_role="student",
            requested_format="Physical Copy",
        )
        self.assertTrue(retry["success"])

    async def test_upvote_toggle_sort_and_filters(self):
        r1 = await self.repo.create_requisition(
            faculty_id="stu-1", faculty_name="Ana", email="a@n.edu", department="BSCS",
            book_title="Clean Code", author="Martin", requester_role="student", requested_format="Online / Digital",
        )
        r2 = await self.repo.create_requisition(
            faculty_id="fac-1", faculty_name="Prof Reyes", email="r@n.edu", department="BSIT",
            book_title="Operating Systems", author="Silberschatz", course_code="IT 302",
            requester_role="faculty", requested_format="Physical Copy",
        )
        id1 = r1["requisition"]["id"]

        v1 = await self.repo.toggle_upvote(id1, "stu-2")
        self.assertTrue(v1["success"] and v1["upvoted"] and v1["upvote_count"] == 2)
        v2 = await self.repo.toggle_upvote(id1, "stu-3")
        self.assertEqual(v2["upvote_count"], 3)

        # Sort by upvotes puts Clean Code first
        by_votes = await self.repo.get_requisitions(sort_by="upvotes")
        self.assertEqual(by_votes[0]["book_title"], "Clean Code")

        # Format filter
        digital_only = await self.repo.get_requisitions(requested_format="Online / Digital")
        self.assertEqual([d["book_title"] for d in digital_only], ["Clean Code"])

        # Role filter
        faculty_only = await self.repo.get_requisitions(requester_role="faculty")
        self.assertEqual([d["book_title"] for d in faculty_only], ["Operating Systems"])

        # Toggle off vote
        v3 = await self.repo.toggle_upvote(id1, "stu-3")
        self.assertFalse(v3["upvoted"])
        self.assertEqual(v3["upvote_count"], 2)

        # Librarian fulfills with catalog link + staff note -> cannot be self-withdrawn anymore
        updated = await self.repo.update_status(
            r2["requisition"]["id"],
            "Available in Library",
            admin_notes="Added EPUB to catalog",
            catalog_book_id="book-algo-1",
        )
        self.assertTrue(updated)
        blocked_cancel = await self.repo.cancel_requisition(r2["requisition"]["id"], "fac-1")
        self.assertFalse(blocked_cancel["success"])

    async def test_duplicate_detection_and_csv_export_columns(self):
        await self.repo.create_requisition(
            faculty_id="stu-1", faculty_name="Ana", email="a@n.edu", department="BSCS",
            book_title="Introduction to Algorithms Workbook", author="CLRS",
            requester_role="student", requested_format="Online / Digital",
        )
        dups = await self.repo.find_duplicate_matches("Algorithms")
        self.assertEqual(len(dups["catalog_matches"]), 1)
        self.assertEqual(dups["catalog_matches"][0]["id"], "book-algo-1")
        self.assertEqual(len(dups["request_matches"]), 1)

        all_reqs = await self.repo.get_requisitions()
        csv_text = self.repo.generate_fmlibs002_csv(all_reqs)
        self.assertIn("REQUESTER ROLE,FORMAT,UPVOTES", csv_text)
        self.assertIn("STUDENT,Online / Digital,1", csv_text)


if __name__ == "__main__":
    unittest.main()
