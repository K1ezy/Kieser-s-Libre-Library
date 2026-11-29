import base64
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
from fastapi import FastAPI

from core.auth.jwt_handler import require_api_user_id
from core.auth.rate_limit import LoginThrottle, RateLimitError, explain_rate_limiter
from core.database.repositories.user_repository import UserRepository
from core.external_api.annotations_router import annotations_router
from core.external_api.opds_router import check_opds_auth


class TestLoginBruteForceThrottleS6(unittest.IsolatedAsyncioTestCase):
    async def test_sixth_attempt_within_minute_is_refused_even_with_correct_password(self):
        throttle = LoginThrottle(max_failures=5, base_lockout_seconds=30, max_lockout_seconds=900)
        now = 1_700_000_000.0
        for _ in range(5):
            await throttle.check_allowed("24-00001", "10.0.0.5", now=now)
            await throttle.record_failure("24-00001", "10.0.0.5", now=now)
            now += 1.0

        # 6th attempt is blocked BEFORE password verification, even if password is right
        with self.assertRaises(RateLimitError) as ctx:
            await throttle.check_allowed("24-00001", "10.0.0.5", now=now)
        self.assertGreater(ctx.exception.retry_after, 0)

        # Even a different identifier from the same IP is blocked during the lockout window
        with self.assertRaises(RateLimitError):
            await throttle.check_allowed("24-00002", "10.0.0.5", now=now)

        # After lockout window passes, login is permitted again
        await throttle.check_allowed("24-00001", "10.0.0.5", now=now + 35.0)

    async def test_authenticate_user_uses_generic_error_and_blocks_after_five_failures(self):
        from core.auth.passwords import hash_password

        repo = UserRepository()
        stored_user = {
            "id": "u-1",
            "username": "alice",
            "email": "alice@nemsu.edu.ph",
            "hashed_password": hash_password("CorrectHorseBattery1!"),
            "is_active": True,
        }
        repo.get_user_by_identifier = AsyncMock(side_effect=lambda ident: stored_user if ident == "alice" else None)

        fresh_throttle = LoginThrottle()
        with patch("core.database.repositories.user_repository.login_throttle", fresh_throttle):
            # Missing account and wrong password produce identical generic error
            with self.assertRaises(ValueError) as missing_err:
                await repo.authenticate_user("ghost_user", "SomePassword123!", client_ip="10.0.0.9")
            with self.assertRaises(ValueError) as bad_pwd_err:
                await repo.authenticate_user("alice", "WrongPassword123!", client_ip="10.0.0.10")
            self.assertEqual(str(missing_err.exception), str(bad_pwd_err.exception))

            # 4 more bad attempts on alice -> 5 total
            for _ in range(4):
                with self.assertRaises(ValueError):
                    await repo.authenticate_user("alice", "WrongPassword123!", client_ip="10.0.0.10")

            # 6th attempt with the CORRECT password must still be refused!
            with self.assertRaises(ValueError) as locked_err:
                await repo.authenticate_user("alice", "CorrectHorseBattery1!", client_ip="10.0.0.10")
            self.assertIn("Too many", str(locked_err.exception))

    async def test_opds_basic_auth_throttles_after_five_failures(self):
        from core.auth.passwords import hash_password

        stored_user = {
            "id": "u-opds",
            "username": "reader1",
            "hashed_password": hash_password("ValidOpdsPass123!"),
            "is_active": True,
        }
        fake_mongo = MagicMock()
        fake_mongo.db = None
        fake_mongo.get_total_user_count = AsyncMock(return_value=1)
        fake_mongo.get_user_by_identifier = AsyncMock(return_value=stored_user)

        def make_req(pwd: str):
            tok = base64.b64encode(f"reader1:{pwd}".encode()).decode()
            req = MagicMock()
            req.headers = {"Authorization": f"Basic {tok}"}
            req.client = MagicMock(host="10.0.0.42")
            return req

        fresh_throttle = LoginThrottle()
        with patch("core.external_api.opds_router.mongo_db", fake_mongo), \
             patch("core.external_api.opds_router.login_throttle", fresh_throttle):
            for _ in range(5):
                self.assertFalse(await check_opds_auth(make_req("WrongPass123!"), allow_initial_setup=False))
            # 6th attempt with the CORRECT password is still rejected
            self.assertFalse(await check_opds_auth(make_req("ValidOpdsPass123!"), allow_initial_setup=False))


class TestExplainRateLimitS3(unittest.IsolatedAsyncioTestCase):
    async def test_anonymous_gets_401_and_eleventh_call_within_minute_gets_429(self):
        app = FastAPI()
        app.include_router(annotations_router)

        async def _fake_stream(*_args, **_kwargs):
            yield "Short academic explanation."

        # 1. Anonymous gets 401
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            anon = await client.post("/api/annotations/explain", json={"passage_text": "hello world"})
            self.assertEqual(anon.status_code, 401)

        # 2. Authenticated user: 10 calls succeed, 11th within 60s gets 429
        explain_rate_limiter.reset()
        app.dependency_overrides[require_api_user_id] = lambda: "student-rate-test"
        with patch("core.external_api.annotations_router.tars_engine.stream_response", side_effect=_fake_stream):
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                for i in range(10):
                    resp = await client.post("/api/annotations/explain", json={"passage_text": f"Passage {i}"})
                    self.assertEqual(resp.status_code, 200, f"Call {i + 1} should succeed")
                eleventh = await client.post("/api/annotations/explain", json={"passage_text": "Passage 11"})
                self.assertEqual(eleventh.status_code, 429)
                self.assertIn("retry-after", {k.lower() for k in eleventh.headers})


if __name__ == "__main__":
    unittest.main()
