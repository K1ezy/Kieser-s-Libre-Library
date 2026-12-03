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
from core.services.user_telemetry import TELEMETRY_CSS, telemetry_engine
from ui.pages.profile import profile_page
from ui.theme import apply_theme


stats_badges.telemetry_engine = telemetry_engine
telemetry_engine.record_viewed_pages('fixture-user', 'fixture-book', 100, [1, 2])


async def _profile(**_kwargs):
    return {'id': 'fixture-user', 'name': 'Fixture Reader', 'username': 'fixture', 'role': 'student'}


async def _stats(**_kwargs):
    return {'reading_count': 1, 'completed_books': 0}


async def _empty(**_kwargs):
    return []


mongo_db.get_user_profile = _profile
mongo_db.get_library_stats = _stats
mongo_db.get_reading_history = _empty
mongo_db.get_user_active_loans = _empty


@ui.page('/profile')
async def fixture_profile():
    if not await require_page_auth(initial_css=TELEMETRY_CSS):
        return
    app.storage.user['user_id'] = 'fixture-user'
    apply_theme()
    await profile_page()


if __name__ == '__main__':
    ui.run(host='127.0.0.1', port=int(sys.argv[1]), show=False,
           storage_secret='profile-activity-fixture-secret', reload=False)
