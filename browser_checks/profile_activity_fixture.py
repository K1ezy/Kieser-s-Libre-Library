"""Isolated production profile page for layout checks without MongoDB."""

import os
import sys
import tempfile
from pathlib import Path

_temp_dir = tempfile.TemporaryDirectory()
os.environ['LIBRE_TELEMETRY_DB'] = str(Path(_temp_dir.name) / 'profile.db')

from nicegui import app, ui

from browser_checks.auth_entry_fixture import login  # noqa: F401
from components.profile import stats_badges
from core.auth.entry_gate import require_page_auth
from core.database.mongo_manager import mongo_db
from core.security.rbac_policy import UserRole
from core.services.user_telemetry import TELEMETRY_CSS, telemetry_engine
from core.utils import media_handler
from ui.pages.profile import profile_page, visitor_profile_page
from ui.theme import apply_theme


for kind in ('avatars', 'covers'):
    directory = Path(_temp_dir.name) / kind
    directory.mkdir()
    app.add_static_files(f'/static/uploads/{kind}', directory)
    setattr(media_handler, 'AVATAR_DIR' if kind == 'avatars' else 'COVER_DIR', directory)
app.add_static_files('/static', Path(__file__).resolve().parents[1] / 'static')

saved_media = {}


async def _update_media(user_id, **media):
    assert user_id == 'fixture-user'
    saved_media.update(media)
    return True

stats_badges.telemetry_engine = telemetry_engine
telemetry_engine.record_viewed_pages('fixture-user', 'fixture-book', 100, [1, 2])


async def _profile(**_kwargs):
    uid = _kwargs.get('user_id')
    if uid == 'fixture-visitor':
        return {'id': 'fixture-visitor', 'name': 'Visitor Preview With A Long Academic Name', 'username': 'visitor',
                'avatar_url': '/static/default_nemsu_cover.jpg', 'email': 'private@example.com'}
    if uid and uid != 'fixture-user':
        return None
    return {'id': 'fixture-user', 'name': 'Fixture Reader', 'username': 'fixture',
            'role': app.storage.user['role'], **saved_media}


async def _stats(**_kwargs):
    return {'reading_count': 1, 'completed_books': 0}


async def _loans(*, user_id):
    assert user_id == 'fixture-user'
    if app.storage.user['role'] == 'faculty':
        return [{'id': 'fixture-loan', 'book_id': 'course-reader', 'book_title': 'Network Reference',
                 'days_remaining': 1, 'is_overdue': False}]
    return []


async def _reading_history(*, user_id):
    assert user_id == 'fixture-user'
    return [{'book_id': 'completed-book', 'status': 'completed'},
            {'book_id': 'fixture-book', 'status': 'reading', 'current_page': 12, 'total_pages': 100}]


async def _books_by_ids(book_ids):
    assert book_ids == ['fixture-book']
    # A legacy reading record can be keyed by an earlier catalog identifier.
    return {'fixture-book': {'id': 'canonical-book', 'title': 'Web Fundamentals'}}


async def _requests(*, faculty_id, requester_role=None, status=None, limit):
    assert faculty_id == 'fixture-user'
    if status == 'Available in Library':
        assert requester_role == 'faculty'
        return [{'book_title': 'Data Structures Reader', 'catalog_book_id': 'course-reader'}]
    assert limit == 1
    title = 'Computing Handbook' if requester_role == 'faculty' else 'Intro to Python'
    return [{'book_title': title, 'status': 'Pending Review'}]


mongo_db.get_user_profile = _profile
mongo_db.update_user_media = _update_media
mongo_db.get_library_stats = _stats
mongo_db.get_reading_history = _reading_history
mongo_db.get_books_by_ids = _books_by_ids
mongo_db.get_requisitions = _requests
mongo_db.get_user_active_loans = _loans


@ui.page('/profile')
async def fixture_profile(fixture_role: str = 'student'):
    if not await require_page_auth(initial_css=TELEMETRY_CSS):
        return
    app.storage.user['user_id'] = 'fixture-user'
    app.storage.user['role'] = UserRole.normalize(fixture_role).value
    apply_theme()
    await profile_page()


@ui.page('/profile/{user_id}')
async def fixture_visitor(user_id: str):
    if not await require_page_auth():
        return
    apply_theme()
    await visitor_profile_page(user_id)


@ui.page('/book-cover-lightbox-check')
async def fixture_book_cover_lightbox():
    from components.book_details.dialogs import open_cover_dialog
    apply_theme()
    ui.button(
        'Open Book Cover Lightbox',
        on_click=lambda: open_cover_dialog('Sample Book Cover', '/static/default_nemsu_cover.jpg', image_only=True),
    ).props('data-testid=home-cover-trigger')


if __name__ == '__main__':
    ui.run(host='127.0.0.1', port=int(sys.argv[1]), show=False,
           storage_secret='profile-activity-fixture-secret', reload=False)
