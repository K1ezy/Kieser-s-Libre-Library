import datetime
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core.services.user_telemetry import UserTelemetryEngine


class TestVerifiedPageViews(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.engine = UserTelemetryEngine(Path(self.temp_dir.name) / 'telemetry.db')

    def analytics(self, year=2026):
        with patch.object(UserTelemetryEngine, '_local_today', return_value=datetime.date(2026, 11, 11)):
            return self.engine.get_accurate_profile_analytics('student', year=year)

    def test_unique_views_are_idempotent_and_dated_when_first_seen(self):
        with patch.object(UserTelemetryEngine, '_local_today', return_value=datetime.date(2026, 10, 5)):
            self.engine.record_viewed_pages('student', 'book-a', 100, [2, 2, 3, 101, 0])
            self.engine.record_viewed_pages('student', 'book-a', 100, [3])
        with patch.object(UserTelemetryEngine, '_local_today', return_value=datetime.date(2026, 11, 11)):
            self.engine.record_viewed_pages('student', 'book-a', 100, [3, 4])
            self.engine.record_viewed_pages('student', 'book-b', 100, [2])

        data = self.analytics()
        self.assertEqual(data['total_pages_year'], 4)
        cells = {day['date']: day for week in data['weeks_matrix'] for day in week['days']}
        self.assertEqual(cells[datetime.date(2026, 10, 5)]['pages'], 2)
        self.assertEqual(cells[datetime.date(2026, 11, 11)]['pages'], 2)

    def test_same_location_can_count_again_in_new_year(self):
        with patch.object(UserTelemetryEngine, '_local_today', return_value=datetime.date(2025, 12, 31)):
            self.engine.record_viewed_pages('student', 'book-a', 100, [7])
        with patch.object(UserTelemetryEngine, '_local_today', return_value=datetime.date(2026, 1, 1)):
            self.engine.record_viewed_pages('student', 'book-a', 100, [7])
        self.assertEqual(self.analytics(2025)['total_pages_year'], 1)
        self.assertEqual(self.analytics(2026)['total_pages_year'], 1)

    def test_legacy_progress_and_status_saves_do_not_become_views(self):
        with self.engine._connect() as conn:
            conn.execute(
                "INSERT INTO user_daily_telemetry (user_id, activity_date, login_count, pages_read) VALUES (?, ?, ?, ?)",
                ('student', '2026-10-05', 2, 370),
            )
        self.engine.record_reading_activity('student', 'book-a', current_page=50, total_pages=100)
        self.engine.sync_from_mongo_progress('student', [{
            'book_id': 'book-b', 'current_page': 80, 'total_pages': 100,
            'last_read_at': datetime.datetime(2026, 10, 5, tzinfo=datetime.timezone.utc).timestamp(),
        }])
        self.assertEqual(self.analytics()['total_pages_year'], 0)

    def test_reader_confirmed_views_are_counted_without_skipped_pages(self):
        with patch.object(UserTelemetryEngine, '_local_today', return_value=datetime.date(2026, 11, 11)):
            self.engine.record_reading_activity(
                'student', 'book-a', current_page=50, total_pages=100, viewed_pages=[1, 50],
            )
        self.assertEqual(self.analytics()['total_pages_year'], 2)
