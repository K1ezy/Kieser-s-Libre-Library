"""Small browser fixture that exercises the production auth gate without MongoDB."""

import json
import sys
from unittest.mock import AsyncMock

from nicegui import ui

from core.auth.entry_gate import GRANT_KEY, require_page_auth, safe_next_path
from core.auth.jwt_handler import clear_user_session, create_access_token, set_user_session
from core.database.mongo_manager import mongo_db
from ui.theme import apply_theme

# Fixture runs without a live MongoDB server; return a healthy active session account.
mongo_db.users.get_session_account = AsyncMock(return_value={
    'role': 'student',
    'is_active': True,
    'session_version': 0,
    'username': 'Browser Test',
    'name': 'Browser Test',
})


@ui.page('/login')
async def login(next: str = '/'):
    apply_theme()
    await ui.context.client.connected(timeout=10)
    clear_user_session()

    shared_checkbox = ui.checkbox('This is a shared computer', value=False)

    async def sign_in():
        token = create_access_token({'sub': 'browser-test-user', 'role': 'student'})
        grant = set_user_session(
            {'id': 'browser-test-user', 'username': 'Browser Test', 'role': 'student'},
            token,
            shared_device=bool(shared_checkbox.value),
        )
        await ui.run_javascript(f"sessionStorage.setItem('{GRANT_KEY}', {json.dumps(grant)})")
        ui.navigate.to(safe_next_path(next))

    ui.button('Sign In', on_click=sign_in)


@ui.page('/')
async def home():
    if not await require_page_auth():
        return
    apply_theme()
    ui.label('Protected Dashboard')
    ui.button('Books', on_click=lambda: ui.navigate.to('/books'))


@ui.page('/books')
async def books(sort: str = ''):
    if not await require_page_auth():
        return
    apply_theme()
    ui.label('Protected Books ' + sort)
    ui.link('Dashboard', '/')


if __name__ == '__main__':
    ui.run(host='127.0.0.1', port=int(sys.argv[1]), show=False,
           storage_secret='browser-auth-fixture-secret', reload=False)
