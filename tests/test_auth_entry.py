import ast
import json
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

from core.auth.entry_gate import grant_matches, require_page_auth, safe_next_path
from core.auth.jwt_handler import clear_user_session, set_user_session


class TestAuthEntryPolicy(unittest.TestCase):
    def test_direct_link_is_local_and_preserved(self):
        self.assertEqual(safe_next_path('/read/book-123?page=4&highlight=term'),
                         '/read/book-123?page=4&highlight=term')
        self.assertEqual(safe_next_path('/analytics?period=7'), '/analytics?period=7')
        for bad in ('https://example.com', '//example.com', '/%2fexample.com',
                    '/static/private', '/read/one/two', '/\\example.com'):
            with self.subTest(bad=bad):
                self.assertEqual(safe_next_path(bad), '/')

    def test_grant_requires_same_tab_and_internal_navigation(self):
        stored = {'auth_tab_id': 'tab-one', 'auth_grant': 'random-secret'}
        self.assertTrue(grant_matches(stored, 'tab-one', 'random-secret', True))
        self.assertFalse(grant_matches(stored, 'tab-two', 'random-secret', True))
        self.assertFalse(grant_matches(stored, 'tab-one', 'random-secret', False))
        self.assertFalse(grant_matches(stored, 'tab-one', 'wrong', True))

    def test_every_protected_page_uses_central_guard(self):
        source = (Path(__file__).resolve().parents[1] / 'main.py').read_text(encoding='utf-8')
        tree = ast.parse(source)
        protected = []
        for function in tree.body:
            if not isinstance(function, ast.AsyncFunctionDef):
                continue
            routes = [decorator.args[0].value for decorator in function.decorator_list
                      if isinstance(decorator, ast.Call)
                      and isinstance(decorator.func, ast.Attribute)
                      and decorator.func.attr == 'page'
                      and decorator.args and isinstance(decorator.args[0], ast.Constant)]
            if routes and routes[0] not in ('/login', '/signup'):
                protected.append((routes[0], function))
        self.assertGreaterEqual(len(protected), 14)
        for route, function in protected:
            with self.subTest(route=route):
                guard = function.body[0]
                self.assertIsInstance(guard, ast.If)
                self.assertIsInstance(guard.test, ast.UnaryOp)
                self.assertIsInstance(guard.test.operand, ast.Await)
                self.assertIsInstance(guard.test.operand.value, ast.Call)
                self.assertEqual(guard.test.operand.value.func.id, 'check_auth')
                self.assertIsInstance(guard.body[0], ast.Return)
        manifest = json.loads((Path(__file__).resolve().parents[1] / 'static' / 'manifest.webmanifest').read_text())
        self.assertEqual(manifest['start_url'], '/login')

    def test_sign_in_binds_grant_to_connected_tab(self):
        fake_app = MagicMock()
        fake_app.storage.user = {}
        fake_context = MagicMock()
        fake_context.client.tab_id = 'connected-tab'
        with patch('core.auth.jwt_handler.app', fake_app), patch('nicegui.context', fake_context):
            grant = set_user_session({'username': 'student'}, 'signed-token')
        self.assertGreater(len(grant), 30)
        self.assertEqual(fake_app.storage.user['auth_tab_id'], 'connected-tab')
        self.assertEqual(fake_app.storage.user['auth_grant'], grant)

    def test_sign_out_redirects_other_tabs(self):
        fake_app = MagicMock()
        fake_app.storage.user = {'token': 'signed-token', 'auth_tab_id': 'one', 'auth_grant': 'grant'}
        current = MagicMock(tab_id='one', has_socket_connection=True)
        current.request.session = {'id': 'browser-session'}
        same_tab = MagicMock(tab_id='one', has_socket_connection=True)
        same_tab.request.session = {'id': 'browser-session'}
        other_tab = MagicMock(tab_id='two', has_socket_connection=True)
        other_tab.request.session = {'id': 'browser-session'}
        unrelated = MagicMock(tab_id='elsewhere', has_socket_connection=True)
        unrelated.request.session = {'id': 'other-session'}
        fake_context = MagicMock()
        fake_context.client = current
        with patch('core.auth.jwt_handler.app', fake_app), \
             patch('nicegui.context', fake_context), \
             patch('nicegui.client.Client.instances', {'current': current, 'same': same_tab,
                                                       'other': other_tab, 'unrelated': unrelated}):
            clear_user_session()
        self.assertNotIn('token', fake_app.storage.user)
        same_tab.open.assert_not_called()
        other_tab.open.assert_called_once_with('/login')
        unrelated.open.assert_not_called()


class TestRouteGate(unittest.IsolatedAsyncioTestCase):
    async def _run_gate(self, *, tab_id='tab-one', grant='random-secret', continuing=True, authenticated=True, account_ok=True):
        client = MagicMock()
        client.tab_id = tab_id
        client.connected = AsyncMock()
        client.request.url.path = '/books'
        client.request.url.query = 'sort=new'
        fake_ui = MagicMock()
        fake_ui.context.client = client
        fake_ui.run_javascript = AsyncMock(return_value={'grant': grant, 'continuing': continuing})
        fake_app = MagicMock()
        fake_app.storage.user = {'auth_tab_id': 'tab-one', 'auth_grant': 'random-secret'}
        with patch('core.auth.entry_gate.ui', fake_ui), \
             patch('core.auth.entry_gate.app', fake_app), \
             patch('core.auth.entry_gate.is_user_authenticated', return_value=authenticated), \
             patch('core.auth.entry_gate.refresh_session_account', AsyncMock(return_value=account_ok)), \
             patch('core.auth.entry_gate.clear_user_session') as clear:
            allowed = await require_page_auth()
        return allowed, fake_ui, clear

    async def test_internal_navigation_stays_signed_in(self):
        allowed, ui, clear = await self._run_gate()
        self.assertTrue(allowed)
        clear.assert_not_called()
        ui.navigate.to.assert_not_called()

    async def test_deleted_or_deactivated_account_goes_to_login(self):
        allowed, ui, clear = await self._run_gate(account_ok=False)
        self.assertFalse(allowed)
        ui.navigate.to.assert_called_once()

    async def test_new_tab_refresh_and_expired_token_go_to_login(self):
        for case in ({'tab_id': 'tab-two'}, {'continuing': False}, {'authenticated': False}):
            with self.subTest(case=case):
                allowed, ui, clear = await self._run_gate(**case)
                self.assertFalse(allowed)
                clear.assert_called_once()
                ui.navigate.to.assert_called_once_with('/login?next=%2Fbooks%3Fsort%3Dnew')


class TestSessionFreshnessS5(unittest.IsolatedAsyncioTestCase):
    async def test_session_version_mismatch_invalidates_session(self):
        from core.auth.jwt_handler import refresh_session_account

        fake_app = MagicMock()
        fake_app.storage.user = {
            'user_id': 'u-staff',
            'session_version': 1,
            'role': 'librarian',
            'token': 'tok',
            'auth_grant': 'g',
        }
        fake_mongo = MagicMock()
        fake_mongo.users.get_session_account = AsyncMock(return_value={
            'role': 'student',
            'is_active': True,
            'session_version': 2,
            'username': 'staffer',
            'name': 'Staffer',
        })
        with patch('core.auth.jwt_handler.app', fake_app), \
             patch('core.database.mongo_manager.mongo_db', fake_mongo), \
             patch('core.auth.jwt_handler.clear_user_session') as clear:
            ok = await refresh_session_account()
        self.assertFalse(ok)
        clear.assert_called_once()

    async def test_demoted_user_is_refused_staff_page_on_next_request(self):
        import main
        from core.auth.jwt_handler import get_current_user_role, refresh_session_account

        fake_app = MagicMock()
        fake_app.storage.user = {
            'user_id': 'u-staff',
            'session_version': 1,
            'role': 'librarian',
        }
        fake_mongo = MagicMock()
        # Simulate role changed in DB to student (even before session_version bump)
        fake_mongo.users.get_session_account = AsyncMock(return_value={
            'role': 'student',
            'is_active': True,
            'session_version': 1,
            'username': 'staffer',
            'name': 'Staffer',
        })

        async def check_auth_with_refresh():
            with patch('core.auth.jwt_handler.app', fake_app), \
                 patch('core.database.mongo_manager.mongo_db', fake_mongo):
                return await refresh_session_account()

        fake_ui = MagicMock()
        with patch.object(main, 'check_auth', side_effect=check_auth_with_refresh), \
             patch('core.auth.jwt_handler.app', fake_app), \
             patch.object(main, 'get_current_user_role', side_effect=lambda: get_current_user_role()), \
             patch.object(main, 'ui', fake_ui), \
             patch.object(main.upload, 'upload_page', AsyncMock()) as upload_render:
            await main.upload_page()

        upload_render.assert_not_awaited()
        fake_ui.navigate.to.assert_called_once_with('/')


if __name__ == '__main__':
    unittest.main()
