import inspect
import unittest
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient
from nicegui import app, storage
from nicegui.client import Client

import main


class TestHTTPHeaders(unittest.TestCase):
    def setUp(self):
        Client.instances.clear()

    def tearDown(self):
        Client.instances.clear()
    def test_login_protects_document_and_only_sets_hsts_over_https(self):
        if app.storage.secret is None:
            storage.set_storage_secret('test-secret')
        if not app.config.has_run_config:
            cfg_kwargs = {
                'reload': False,
                'title': 'Libre Library',
                'viewport': 'width=device-width, initial-scale=1',
                'favicon': None,
                'dark': False,
                'language': 'en-US',
                'binding_refresh_interval': None,
                'reconnect_timeout': 3.0,
                'message_history_length': 0,
                'tailwind': True,
                'prod_js': True,
                'show_welcome_message': False,
            }
            sig_params = inspect.signature(app.config.add_run_config).parameters
            if 'unocss' in sig_params:
                cfg_kwargs['unocss'] = None
            if 'markdown' in sig_params:
                cfg_kwargs['markdown'] = False
            app.config.add_run_config(**cfg_kwargs)
        with patch.object(main, 'init_app_startup', AsyncMock()), \
             patch.object(main, 'shutdown_app', AsyncMock()), \
             patch.object(main, 'shutdown_client', AsyncMock()):
            for scheme in ('http', 'https'):
                with self.subTest(scheme=scheme):
                    with TestClient(app, base_url=f'{scheme}://testserver') as client:
                        response = client.get('/login')
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.headers['x-content-type-options'], 'nosniff')
                    self.assertEqual(response.headers['referrer-policy'], 'same-origin')
                    self.assertIn("frame-ancestors 'self'", response.headers['content-security-policy-report-only'])
                    self.assertEqual(response.headers['x-frame-options'], 'SAMEORIGIN')
                    self.assertEqual('strict-transport-security' in response.headers, scheme == 'https')

            with TestClient(app, base_url='http://testserver') as client:
                forwarded = client.get('/login', headers={'X-Forwarded-Proto': 'https'})
            self.assertEqual(forwarded.status_code, 200)
            self.assertIn('strict-transport-security', forwarded.headers)
