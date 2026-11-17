import unittest
from unittest.mock import AsyncMock, MagicMock

from core.database.models import BookMetadata
from core.database.repositories.attendance_repository import AttendanceRepository


class TestQuestionnaireFlows(unittest.IsolatedAsyncioTestCase):
    async def test_visit_history_is_bounded_and_scoped_to_owner(self):
        db = MagicMock()
        cursor = db["attendance_logs"].find.return_value
        cursor.sort.return_value = cursor
        cursor.limit.return_value = cursor
        cursor.to_list = AsyncMock(return_value=[{"date_str": "2026-11-10"}])

        visits = await AttendanceRepository(db).get_user_visit_history(
            user_id="student-1", identifier="26-00001", limit=500
        )

        self.assertEqual(visits, [{"date_str": "2026-11-10"}])
        query = db["attendance_logs"].find.call_args.args[0]
        self.assertEqual(query["$or"][0], {"user_id": "student-1"})
        self.assertEqual(query["$or"][1]["user_id"], None)
        self.assertEqual(query["$or"][1]["$or"], [
            {"institutional_id": "26-00001"}, {"student_id": "26-00001"},
        ])
        cursor.limit.assert_called_once_with(50)
        self.assertEqual(db["attendance_logs"].find.call_args.args[1]["_id"], 0)

    async def test_visit_history_requires_signed_in_user(self):
        db = MagicMock()
        visits = await AttendanceRepository(db).get_user_visit_history(
            user_id="", identifier="26-00001"
        )
        self.assertEqual(visits, [])
        db["attendance_logs"].find.assert_not_called()

    async def test_visit_history_reports_database_outage(self):
        with self.assertRaisesRegex(RuntimeError, "temporarily unavailable"):
            await AttendanceRepository().get_user_visit_history("student-1")

    def test_source_campus_is_saved_in_book_metadata(self):
        book = BookMetadata(title="Shared textbook", source_campus="Cantilan Campus")
        self.assertEqual(book.model_dump()["source_campus"], "Cantilan Campus")


if __name__ == "__main__":
    unittest.main()
