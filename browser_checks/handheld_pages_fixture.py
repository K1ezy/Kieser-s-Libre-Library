"""Render production handheld pages with disposable, deterministic test data."""

import os
import sys
import tempfile
from functools import wraps
from pathlib import Path
from unittest.mock import AsyncMock, Mock

scratch = tempfile.TemporaryDirectory()
root = Path(scratch.name)
os.environ['NICEGUI_STORAGE_PATH'] = str(root / 'nicegui')
os.environ['LIBRE_TELEMETRY_DB'] = str(root / 'telemetry.db')

from nicegui import app, ui

from core.config import settings
from core.database.mongo_manager import mongo_db
from ui.pages import admin, analytics, attendance, auth, book_collection, book_details, chat, home, librarian
from ui.pages import reader_interface, requisitions, upload
from ui.theme import apply_theme

static = Path(__file__).resolve().parents[1] / 'static'
app.add_static_files('/static', str(static))
for name in ('sw.js', 'manifest.webmanifest'):
    app.add_static_file(url_path=f'/{name}', local_file=static / name)

story = root / 'data' / 'books' / 'fixture-book' / 'field-notes.txt'
story.parent.mkdir(parents=True)
story.write_text('Field notes from the library.\n\n' * 30, encoding='utf-8')
book = {
    'id': 'fixture-book', 'title': 'Field Notes on Library Collections and Institutional Research',
    'author': 'Sample Author', 'display_author': 'Sample Author', 'file_type': 'TXT',
    'source_campus': 'Tandag Campus', 'local_path': str(story),
}
profile = {'name': 'Fixture Reader', 'username': 'Fixture Reader', 'program': 'BSCS', 'institutional_id': '23-00125'}
history = [{'book_id': book['id'], 'status': 'reading', 'current_page': 1, 'total_pages': 2}]
request = {
    'id': 'fixture-request', 'book_title': 'Requested textbook', 'status': 'Pending Review',
    'faculty_name': 'Fixture Faculty', 'requester_role': 'faculty',
}

for method, value in {
    'get_total_book_count': 1,
    'get_recent_books': [book],
    'get_books_by_ids': {book['id']: book},
    'get_catalog_facets': {'authors': [book['author']], 'campuses': [book['source_campus']]},
    'get_reading_history': history,
    'get_user_favorite_book_ids': [],
    'get_user_profile': profile,
    'get_user_active_loans': [],
    'is_book_favorited': False,
    'get_book_details': book,
    'get_or_resolve_page_count': 2,
    'get_reader_preferences': {},
    'get_chat_sessions': [],
    'get_full_session_messages': [],
    'get_today_attendance_logs': [],
    'get_active_checked_in_count': 0,
    'get_total_visitors_count': 0,
    'get_user_today_attendance': {},
    'get_user_visit_history': [],
    'get_attendance_live_metrics': {},
    'get_requisition_status_counts': {'Pending Review': 1},
    'count_user_pending_requisitions': 0,
    'get_requisitions': [request],
    'get_all_books': [book],
    'get_program_attendance_distribution': {'BSCS': 2},
    'get_hourly_attendance_distribution': {},
    'get_purpose_attendance_distribution': {},
    'get_department_requisition_counts': {'BSCS': 1},
    'get_catalog_format_counts': {'total': 1},
    'get_circulation_stats': {},
    'get_all_loans': [],
    'get_system_diagnostics': {},
    'get_all_users': [{**profile, 'id': 'fixture-user', 'role': 'student'}],
}.items():
    setattr(mongo_db, method, AsyncMock(return_value=value))


async def get_books_page(*, format_filter, **kwargs):
    items = [book] if format_filter in ('All', book['file_type']) else []
    return {'items': items, 'total': len(items)}


mongo_db.get_books_page = get_books_page

mongo_db.books.get_recent_books = AsyncMock(return_value=[book])
mongo_db.progress.get_reading_history = AsyncMock(return_value=history)
mongo_db.progress.get_reading_progress = AsyncMock(return_value=None)
mongo_db.attendance.get_logs_filtered = AsyncMock(return_value=[])
mongo_db.syllabus.sync_approved_requisitions_to_books = AsyncMock()
mongo_db.syllabus.get_available_course_scopes = AsyncMock(return_value=[])
mongo_db.resolve_document_path = Mock(return_value=story)
admin.tars_archive.get_collection_stats = Mock(return_value={'status': 'Online'})
book_details.book_details_service.load_book_data = AsyncMock(return_value=(book, None))
reader_interface.settings = Mock(wraps=settings, BASE_DIR=root)


def route(path):
    def decorate(page):
        @wraps(page)
        async def render(*args, **kwargs):
            apply_theme()
            ui.context.client.content.classes('libre-page-ready')
            await page(*args, **kwargs)

        ui.page(path)(render)
        return render
    return decorate


@ui.page('/fixture-session')
def fixture_session(role: str = 'student', theme: str = 'light', scale: str = '100'):
    app.storage.user.update(
        user_id='fixture-user', username=profile['name'], role=role, theme_mode=theme, text_scale=scale,
    )
    ui.label('Fixture session ready')


for path, page in (
    ('/login', auth.login_page),
    ('/signup', auth.signup_page),
    ('/', home.home_page),
    ('/books', book_collection.books_page),
    ('/book/{book_id}', book_details.book_page),
    ('/read/{book_id}', reader_interface.reader_page),
    ('/chat', chat.chat_page),
    ('/attendance', attendance.attendance_page),
    ('/requisitions', requisitions.requisitions_page),
    ('/upload', upload.upload_page),
    ('/analytics', analytics.analytics_page),
    ('/librarian', librarian.librarian_dashboard),
    ('/admin', admin.admin_dashboard),
):
    route(path)(page)


if __name__ == '__main__':
    ui.run(host='127.0.0.1', port=int(sys.argv[1]), show=False, reload=False, storage_secret='handheld-fixture')
