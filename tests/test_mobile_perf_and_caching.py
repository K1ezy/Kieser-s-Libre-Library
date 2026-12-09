"""Regression tests for mobile loading performance, SSR auth gating, and caching."""

import os
from pathlib import Path
import tempfile
import time
import types
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from starlette.requests import Request


class TestInstantSsrAuthGate(unittest.IsolatedAsyncioTestCase):
    async def test_require_page_auth_never_awaits_websocket_or_js(self):
        from core.auth import entry_gate

        fake_client = types.SimpleNamespace(
            tab_id='tab-ssr-1',
            connected=AsyncMock(side_effect=AssertionError('client.connected() must not be called')),
            request=types.SimpleNamespace(url=types.SimpleNamespace(path='/books', query='q=python')),
        )
        fake_storage = {'user_id': 'u-1', 'auth_grant': 'grant-1', 'last_active_at': time.time()}

        with patch.object(entry_gate.ui, 'add_css'), \
             patch.object(entry_gate.ui, 'add_head_html'), \
             patch.object(entry_gate.ui, 'run_javascript', AsyncMock(side_effect=AssertionError('run_javascript must not be called'))), \
             patch.object(entry_gate.ui, 'navigate') as mock_nav, \
             patch.object(entry_gate.ui, 'context', types.SimpleNamespace(client=fake_client)), \
             patch.object(entry_gate.app, 'storage', types.SimpleNamespace(user=fake_storage)), \
             patch.object(entry_gate, 'is_user_authenticated', return_value=True), \
             patch.object(entry_gate, 'refresh_session_account', AsyncMock(return_value=True)):
            ok = await entry_gate.require_page_auth()

        self.assertTrue(ok)
        fake_client.connected.assert_not_awaited()
        mock_nav.to.assert_not_called()

    async def test_require_page_auth_redirects_immediately_when_unauthenticated(self):
        from core.auth import entry_gate

        fake_client = types.SimpleNamespace(
            tab_id='',
            connected=AsyncMock(side_effect=AssertionError('client.connected() must not be called')),
            request=types.SimpleNamespace(url=types.SimpleNamespace(path='/profile', query='')),
        )
        fake_storage = {}

        with patch.object(entry_gate.ui, 'add_css'), \
             patch.object(entry_gate.ui, 'add_head_html'), \
             patch.object(entry_gate.ui, 'run_javascript', AsyncMock(side_effect=AssertionError('run_javascript must not be called'))), \
             patch.object(entry_gate.ui, 'navigate') as mock_nav, \
             patch.object(entry_gate.ui, 'context', types.SimpleNamespace(client=fake_client)), \
             patch.object(entry_gate.app, 'storage', types.SimpleNamespace(user=fake_storage)), \
             patch.object(entry_gate, 'is_user_authenticated', return_value=False), \
             patch.object(entry_gate, 'clear_user_session') as mock_clear:
            ok = await entry_gate.require_page_auth()

        self.assertFalse(ok)
        mock_clear.assert_called_once()
        mock_nav.to.assert_called_once_with('/login?next=%2Fprofile')


class TestSessionAccountTtlCache(unittest.IsolatedAsyncioTestCase):
    async def test_ttl_cache_avoids_redundant_db_hits_and_invalidates_immediately(self):
        from core.auth import jwt_handler
        from core.database import mongo_manager

        jwt_handler.invalidate_session_account_cache()
        fake_users = MagicMock()
        fake_users.get_session_account = AsyncMock(return_value={
            'id': 'u-cache-1',
            'role': 'student',
            'username': 'reader1',
            'name': 'Reader One',
            'is_active': True,
            'session_version': 2,
        })
        fake_storage = {
            'user_id': 'u-cache-1',
            'role': 'student',
            'username': 'reader1',
            'name': 'Reader One',
            'session_version': 2,
            'issued_at': time.time(),
            'last_active_at': time.time(),
        }

        with patch.object(jwt_handler.app, 'storage', types.SimpleNamespace(user=fake_storage)), \
             patch.object(mongo_manager.mongo_db, 'users', fake_users):
            self.assertTrue(await jwt_handler.refresh_session_account())
            self.assertTrue(await jwt_handler.refresh_session_account())
            self.assertEqual(fake_users.get_session_account.await_count, 1)

            jwt_handler.invalidate_session_account_cache('u-cache-1')
            self.assertTrue(await jwt_handler.refresh_session_account())
            self.assertEqual(fake_users.get_session_account.await_count, 2)

            # Deactivated user invalidates cache and clears session
            fake_users.get_session_account.return_value = {
                'id': 'u-cache-1',
                'is_active': False,
                'session_version': 3,
            }
            jwt_handler.invalidate_session_account_cache('u-cache-1')
            self.assertFalse(await jwt_handler.refresh_session_account())
            self.assertNotIn('user_id', fake_storage)

        jwt_handler.invalidate_session_account_cache()


class TestBookCoverCaching(unittest.IsolatedAsyncioTestCase):
    async def test_protected_book_file_caches_covers_but_not_documents(self):
        import main

        book_id = 'test-cache-book-001'
        with tempfile.TemporaryDirectory() as tmp:
            books_root = Path(tmp)
            book_dir = books_root / book_id
            book_dir.mkdir(parents=True, exist_ok=True)
            (book_dir / 'cover.jpg').write_bytes(b'\xff\xd8\xff\xd9')
            (book_dir / 'document.pdf').write_bytes(b'%PDF-1.4\n%%EOF')

            scope = {'type': 'http', 'method': 'GET', 'path': f'/static_books/{book_id}/cover.jpg', 'headers': []}
            req = Request(scope)

            with patch.object(main, 'ORGANIZED_BOOKS_DIR', books_root), \
                 patch.object(main, 'session_user_id', AsyncMock(return_value='u-1')):
                cover_resp = await main.protected_book_file(book_id, 'cover.jpg', req)
                pdf_resp = await main.protected_book_file(book_id, 'document.pdf', req)

        self.assertEqual(cover_resp.status_code, 200)
        self.assertEqual(cover_resp.headers.get('cache-control'), 'private, max-age=86400')
        self.assertEqual(pdf_resp.status_code, 200)
        self.assertEqual(pdf_resp.headers.get('cache-control'), 'private, no-store')

    def test_get_disk_cover_url_includes_mtime_and_invalidates(self):
        from components import book_card

        book_id = 'test-mtime-book-002'
        book_card.invalidate_cover_cache(book_id)
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            cover = base / 'data' / 'books' / book_id / 'cover.jpg'
            cover.parent.mkdir(parents=True, exist_ok=True)
            cover.write_bytes(b'\xff\xd8\xff\xd9')
            os.utime(cover, (1700000000, 1700000000))

            with patch.object(book_card.settings, 'BASE_DIR', base):
                url1 = book_card.get_disk_cover_url(book_id)
                self.assertEqual(url1, f'/static_books/{book_id}/cover.jpg?v=1700000000')
                self.assertTrue(book_card.has_disk_cover(book_id))

                os.utime(cover, (1700000999, 1700000999))
                # Still cached until invalidated
                self.assertEqual(book_card.get_disk_cover_url(book_id), url1)

                book_card.invalidate_cover_cache(book_id)
                self.assertEqual(
                    book_card.get_disk_cover_url(book_id),
                    f'/static_books/{book_id}/cover.jpg?v=1700000999',
                )
        book_card.invalidate_cover_cache(book_id)


class TestStaticAndServiceWorkerOptimization(unittest.TestCase):
    def test_theme_head_omits_render_blocking_cropper_assets(self):
        from ui.theme import _render_theme_head_html

        head_html = _render_theme_head_html('light')
        self.assertNotIn('cropper.min.css', head_html)
        self.assertNotIn('cropper.min.js', head_html)

    def test_service_worker_caches_immutable_nicegui_assets_on_v2(self):
        sw_text = (Path(__file__).resolve().parents[1] / 'static' / 'sw.js').read_text(encoding='utf-8')
        self.assertIn("const CACHE = 'libre-static-v2';", sw_text)
        self.assertIn("url.pathname.startsWith('/_nicegui/')", sw_text)
        self.assertNotIn("startsWith('/api/')", sw_text)
        self.assertNotIn("startsWith('/protected_ids/')", sw_text)
        self.assertNotIn("startsWith('/static_books/')", sw_text)


if __name__ == '__main__':
    unittest.main()
