import inspect
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient
from nicegui import app, storage
from nicegui.client import Client

import main


class TestDockerAndHealthS9(unittest.TestCase):
    def setUp(self):
        Client.instances.clear()

    def tearDown(self):
        Client.instances.clear()

    def test_healthz_endpoint_returns_ok(self):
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
        from core.database.mongo_manager import mongo_db
        with patch.object(main, 'init_app_startup', AsyncMock()), \
             patch.object(main, 'shutdown_app', AsyncMock()), \
             patch.object(main, 'shutdown_client', AsyncMock()), \
             patch.object(mongo_db, 'client', None):
            with TestClient(app, base_url='http://testserver') as client:
                resp = client.get('/healthz')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json().get('status'), 'ok')

    def test_docker_compose_hides_mongo_port_and_enables_auth(self):
        compose = Path('docker-compose.yml').read_text(encoding='utf-8')
        self.assertNotIn('27017:27017', compose)
        self.assertIn('MONGO_INITDB_ROOT_USERNAME', compose)
        self.assertIn('MONGO_INITDB_ROOT_PASSWORD', compose)

    def test_dockerfile_is_multistage_non_root_with_healthcheck(self):
        dockerfile = Path('Dockerfile').read_text(encoding='utf-8')
        self.assertGreaterEqual(dockerfile.count('FROM '), 2)
        self.assertIn('USER ', dockerfile)
        self.assertNotIn('USER root', dockerfile.splitlines()[-10:])
        self.assertIn('HEALTHCHECK', dockerfile)
        self.assertIn('/healthz', dockerfile)


if __name__ == '__main__':
    unittest.main()
