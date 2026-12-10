"""TDD regression tests for Oracle Cloud Always Free (OCI) security, proxy, threading & deploy config."""

from pathlib import Path
from types import SimpleNamespace
import os
import unittest
from unittest.mock import patch

from core.ai_engine import llm_engine
from core.auth.rate_limit import extract_client_ip
from core.config import Settings

REPO_ROOT = Path(__file__).resolve().parent.parent


def _fake_request(peer_ip: str, headers: dict | None = None):
    return SimpleNamespace(
        client=SimpleNamespace(host=peer_ip),
        headers=headers or {},
    )


class TestOCIRuntimeHardening(unittest.TestCase):
    def test_settings_proxy_port_and_cookie_defaults_and_overrides(self):
        default_cfg = Settings(_env_file=None)
        self.assertEqual(default_cfg.PORT, 8080)
        self.assertEqual(default_cfg.FORWARDED_ALLOW_IPS, "127.0.0.1,::1")
        self.assertFalse(default_cfg.SESSION_HTTPS_ONLY)

        prod_cfg = Settings(
            _env_file=None,
            PORT=9090,
            FORWARDED_ALLOW_IPS="127.0.0.1,172.16.0.0/12",
            SESSION_HTTPS_ONLY=True,
        )
        self.assertEqual(prod_cfg.PORT, 9090)
        self.assertEqual(prod_cfg.FORWARDED_ALLOW_IPS, "127.0.0.1,172.16.0.0/12")
        self.assertTrue(prod_cfg.SESSION_HTTPS_ONLY)

    def test_extract_client_ip_ignores_forged_xff_from_untrusted_peer(self):
        req = _fake_request("198.51.100.10", {"x-forwarded-for": "1.2.3.4"})
        self.assertEqual(
            extract_client_ip(req, trusted_proxies="127.0.0.1,::1,172.16.0.0/12"),
            "198.51.100.10",
        )

    def test_extract_client_ip_honors_loopback_proxy(self):
        req = _fake_request("127.0.0.1", {"x-forwarded-for": "203.0.113.5"})
        self.assertEqual(
            extract_client_ip(req, trusted_proxies="127.0.0.1,::1"),
            "203.0.113.5",
        )

    def test_extract_client_ip_blocks_leftmost_xff_spoofing_behind_docker_caddy(self):
        req = _fake_request("172.18.0.3", {"x-forwarded-for": "9.9.9.9, 203.0.113.5"})
        self.assertEqual(
            extract_client_ip(req, trusted_proxies="127.0.0.1,::1,172.16.0.0/12"),
            "203.0.113.5",
        )

    def test_extract_client_ip_skips_multiple_trusted_proxy_hops(self):
        req = _fake_request("172.18.0.3", {"x-forwarded-for": "203.0.113.5, 172.18.0.2"})
        self.assertEqual(
            extract_client_ip(req, trusted_proxies="127.0.0.1,::1,172.16.0.0/12"),
            "203.0.113.5",
        )

    def test_extract_client_ip_wildcard_uses_rightmost_hop(self):
        req = _fake_request("172.18.0.3", {"x-forwarded-for": "9.9.9.9, 203.0.113.5"})
        self.assertEqual(
            extract_client_ip(req, trusted_proxies="*"),
            "203.0.113.5",
        )

    def test_compute_llm_threads_for_2core_oci_and_multicore_hosts(self):
        self.assertEqual(llm_engine.compute_llm_threads(cpu_count=2, requested=2), 2)
        self.assertEqual(llm_engine.compute_llm_threads(cpu_count=2, requested=4), 2)
        self.assertEqual(llm_engine.compute_llm_threads(cpu_count=8, requested=8), 6)
        self.assertEqual(llm_engine.compute_llm_threads(cpu_count=1, requested=4), 1)


class TestOCIDeploymentArtifacts(unittest.TestCase):
    def test_prod_compose_security_and_resource_invariants(self):
        compose_path = REPO_ROOT / "deploy" / "docker-compose.prod.yml"
        self.assertTrue(compose_path.exists(), "deploy/docker-compose.prod.yml must exist")
        text = compose_path.read_text(encoding="utf-8")
        for required in (
            "ports: !reset []",
            "caddy:2-alpine",
            "SESSION_HTTPS_ONLY=true",
            "RELOAD=false",
            "FORWARDED_ALLOW_IPS=127.0.0.1,::1,172.16.0.0/12,10.0.0.0/8",
            "no-new-privileges:true",
            "--wiredTigerCacheSizeGB",
            "max-size:",
            "LIBRE_TELEMETRY_DB=/app/data/libre_library.db",
        ):
            self.assertIn(required, text, f"Missing required directive in docker-compose.prod.yml: {required}")

    def test_caddyfile_proxy_compression_and_security_headers(self):
        caddy_path = REPO_ROOT / "deploy" / "Caddyfile"
        self.assertTrue(caddy_path.exists(), "deploy/Caddyfile must exist")
        text = caddy_path.read_text(encoding="utf-8")
        for required in (
            "libre-library:8080",
            "encode zstd gzip",
            "request_body",
            "105MB",
            "flush_interval -1",
            "Permissions-Policy",
        ):
            self.assertIn(required, text, f"Missing required directive in Caddyfile: {required}")

    def test_oci_env_budget_backup_and_runbook_exist(self):
        env_example = REPO_ROOT / "deploy" / "env.oci.example"
        budget_sh = REPO_ROOT / "deploy" / "setup_oci_budget.sh"
        backup_sh = REPO_ROOT / "deploy" / "oci_backup_cron.sh"
        deploy_md = REPO_ROOT / "deploy" / "OCI_DEPLOY.md"

        for p in (env_example, budget_sh, backup_sh, deploy_md):
            self.assertTrue(p.exists(), f"{p} must exist")
            self.assertGreater(len(p.read_text(encoding="utf-8").strip()), 100)

        budget_text = budget_sh.read_text(encoding="utf-8")
        self.assertIn("oci budgets budget", budget_text)
        self.assertIn("libre-library-monthly-cap", budget_text)
        self.assertIn("ACTUAL", budget_text)
        self.assertIn("FORECAST", budget_text)

        md_text = deploy_md.read_text(encoding="utf-8")
        self.assertIn("$1", md_text)
        self.assertIn("$3", md_text)
        self.assertIn("VM.Standard.A1.Flex", md_text)
        self.assertIn("tools/backup.py", md_text)

    def test_backup_default_paths_resolve_cleanly(self):
        from tools import backup as backup_mod

        targets = backup_mod._default_file_targets()
        self.assertIn("user_ids", targets)
        self.assertTrue(str(targets["user_ids"]).endswith(str(Path("data") / "user_ids")))

        with patch.dict(os.environ, {"LIBRE_TELEMETRY_DB": "/app/data/libre_library.db"}):
            self.assertEqual(backup_mod._default_telemetry_db_path(), Path("/app/data/libre_library.db"))


if __name__ == "__main__":
    unittest.main()
