import unittest
from unittest.mock import AsyncMock, MagicMock

from core.database.repositories.attendance_repository import AttendanceRepository


class TestAnalyticsData(unittest.IsolatedAsyncioTestCase):
    async def test_empty_period_has_no_fabricated_program_or_purpose_data(self):
        db = MagicMock()
        cursor = db["attendance_logs"].aggregate.return_value
        cursor.to_list = AsyncMock(return_value=[])
        repo = AttendanceRepository(db)

        self.assertEqual(await repo.get_program_distribution(days=7), {})
        self.assertEqual(await repo.get_purpose_distribution(days=7), {})
        self.assertIn("$match", db["attendance_logs"].aggregate.call_args.args[0][0])

    async def test_all_time_aggregation_has_no_date_filter(self):
        db = MagicMock()
        db["attendance_logs"].aggregate.return_value.to_list = AsyncMock(return_value=[])
        await AttendanceRepository(db).get_program_distribution(days=None)
        pipeline = db["attendance_logs"].aggregate.call_args.args[0]
        self.assertEqual(list(pipeline[0]), ["$group"])

    async def test_empty_hourly_distribution_is_zero(self):
        db = MagicMock()
        db["attendance_logs"].aggregate.return_value.to_list = AsyncMock(return_value=[])
        result = await AttendanceRepository(db).get_hourly_distribution(days=30)
        self.assertEqual(result, {hour: 0 for hour in range(8, 18)})


if __name__ == "__main__":
    unittest.main()
