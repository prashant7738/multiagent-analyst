import base64
import hashlib
import os
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest import mock

from fastapi.testclient import TestClient

from api.app import app
from api.routes import auth as auth_routes
from api.services import crypto
from api.services.auth_store import PostgresAuthStore, hash_token
from api.services.passwords import hash_password, verify_password
from api.services.rate_limit import SlidingWindowLimiter, TooManyAttemptsError


def legacy_pbkdf2_hash(password: str, rounds: int = 29000) -> str:
    """Build a hash in the old passlib ``pbkdf2_sha256`` format (adapted base64)."""
    salt = os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, rounds)

    def ab64(raw: bytes) -> str:
        return base64.b64encode(raw).decode().rstrip("=").replace("+", ".")

    return f"$pbkdf2-sha256${rounds}${ab64(salt)}${ab64(digest)}"


class TestPasswords(unittest.TestCase):
    def test_round_trip_and_wrong_password(self):
        stored = hash_password("correct horse")
        self.assertTrue(stored.startswith("scrypt$"))
        self.assertEqual(verify_password("correct horse", stored), (True, False))
        self.assertEqual(verify_password("wrong", stored), (False, False))

    def test_hashes_are_salted(self):
        self.assertNotEqual(hash_password("same"), hash_password("same"))

    def test_legacy_pbkdf2_hash_verifies_and_requests_rehash(self):
        legacy = legacy_pbkdf2_hash("old-password")
        self.assertEqual(verify_password("old-password", legacy), (True, True))
        self.assertEqual(verify_password("nope", legacy), (False, False))

    def test_unknown_account_or_garbage_hash_is_rejected(self):
        self.assertEqual(verify_password("x", None), (False, False))
        self.assertEqual(verify_password("x", "not-a-hash"), (False, False))
        self.assertEqual(verify_password("x", "scrypt$bad"), (False, False))


class TestRateLimiter(unittest.TestCase):
    def test_blocks_after_limit_and_expires(self):
        now = [0.0]
        limiter = SlidingWindowLimiter(2, 60, clock=lambda: now[0])
        limiter.check("k")
        limiter.record("k")
        limiter.record("k")
        with self.assertRaises(TooManyAttemptsError) as ctx:
            limiter.check("k")
        self.assertGreaterEqual(ctx.exception.retry_after, 1)
        now[0] = 61.0
        limiter.check("k")

    def test_reset_clears_key_and_keys_are_independent(self):
        limiter = SlidingWindowLimiter(1, 60)
        limiter.record("a")
        limiter.check("b")
        limiter.reset("a")
        limiter.check("a")


class FakeAuthStore:
    def __init__(self):
        self.calls = 0

    def authenticate_user(self, email, password):
        self.calls += 1
        if password == "good-password":
            return {"user_id": "u1", "name": "U", "email": email, "created_at": datetime.now(timezone.utc)}
        return None

    def create_session(self, user_id):
        return "token-" + user_id

    def create_user(self, name, email, password):
        return {"user_id": "u1", "name": name, "email": email, "created_at": datetime.now(timezone.utc)}


class TestAuthRoutesRateLimiting(unittest.TestCase):
    def setUp(self):
        auth_routes.reset_rate_limiters()
        self.store = FakeAuthStore()
        self.settings = SimpleNamespace(
            database_url="x",
            login_max_failures=3,
            login_window_seconds=900,
            signup_max_per_window=2,
            signup_window_seconds=3600,
            trust_proxy_headers=False,
        )
        app.dependency_overrides[auth_routes.get_auth_store] = lambda: self.store
        app.dependency_overrides[auth_routes.get_settings] = lambda: self.settings
        self.client = TestClient(app)

    def tearDown(self):
        app.dependency_overrides.clear()
        auth_routes.reset_rate_limiters()

    def _login(self, password, email="a@example.com"):
        return self.client.post("/api/auth/login", json={"email": email, "password": password})

    def test_login_locks_out_after_repeated_failures_with_retry_after(self):
        for _ in range(3):
            self.assertEqual(self._login("bad").status_code, 401)
        locked = self._login("good-password")
        self.assertEqual(locked.status_code, 429)
        self.assertIn("Retry-After", locked.headers)
        self.assertEqual(self.store.calls, 3)

    def test_successful_login_resets_the_account_counter(self):
        self._login("bad")
        self._login("bad")
        self.assertEqual(self._login("good-password").status_code, 200)
        self.assertEqual(self._login("bad").status_code, 401)

    def test_signup_is_rate_limited_per_ip(self):
        body = {"name": "N", "email": "n@example.com", "password": "longenough"}
        self.assertEqual(self.client.post("/api/auth/signup", json=body).status_code, 201)
        self.assertEqual(self.client.post("/api/auth/signup", json=body).status_code, 201)
        self.assertEqual(self.client.post("/api/auth/signup", json=body).status_code, 429)

    def test_forwarded_for_only_trusted_when_configured(self):
        self.settings.trust_proxy_headers = True
        for _ in range(3):
            self._login_from("1.1.1.1", "bad", email="x1@example.com")
        # A different client behind the same proxy is not locked out.
        resp = self._login_from("2.2.2.2", "good-password", email="x2@example.com")
        self.assertEqual(resp.status_code, 200)

    def _login_from(self, ip, password, email):
        return self.client.post(
            "/api/auth/login",
            json={"email": email, "password": password},
            headers={"X-Forwarded-For": ip},
        )


class TestEncryptionKeyPolicy(unittest.TestCase):
    def setUp(self):
        crypto._fernet = None

    def tearDown(self):
        crypto._fernet = None

    def test_production_without_key_refuses_to_start(self):
        env = {"APP_ENV": "production", "APP_ENCRYPTION_KEY": ""}
        with mock.patch.dict(os.environ, env):
            with self.assertRaises(crypto.MissingEncryptionKeyError):
                crypto.validate_configuration()

    def test_arbitrary_secret_string_is_accepted_and_round_trips(self):
        with mock.patch.dict(os.environ, {"APP_ENV": "production", "APP_ENCRYPTION_KEY": "not a fernet key!"}):
            crypto.validate_configuration()
            self.assertEqual(crypto.decrypt(crypto.encrypt("sk-secret")), "sk-secret")

    def test_valid_fernet_key_is_used_as_is(self):
        from cryptography.fernet import Fernet

        key = Fernet.generate_key().decode()
        with mock.patch.dict(os.environ, {"APP_ENCRYPTION_KEY": key}):
            token = crypto.encrypt("v")
        self.assertEqual(Fernet(key.encode()).decrypt(token.encode()), b"v")


TEST_DSN = os.getenv("TEST_DATABASE_URL")


@unittest.skipUnless(TEST_DSN, "set TEST_DATABASE_URL to run Postgres integration tests")
class TestPostgresAuthStore(unittest.TestCase):
    def setUp(self):
        suffix = os.urandom(4).hex()
        self.store = PostgresAuthStore(
            TEST_DSN, schema="public", table=f"users_{suffix}", sessions_table=f"sessions_{suffix}",
            idle_ttl_seconds=3600, max_ttl_seconds=7200,
        )
        self.user = self.store.create_user("Test", f"t{suffix}@example.com", "password123")

    def _fetch(self, query, params=()):
        from psycopg import sql  # noqa: F401
        from api.services.db_pool import get_pool

        with get_pool(TEST_DSN).connection() as conn, conn.cursor() as cur:
            cur.execute(query, params)
            return cur.fetchall() if cur.description else cur.rowcount

    def test_token_is_stored_hashed_and_resolves_to_user(self):
        token = self.store.create_session(self.user["user_id"])
        rows = self._fetch(f"SELECT * FROM {self.store.sessions_table}")
        self.assertEqual(len(rows), 1)
        self.assertNotIn(token, str(rows[0]))
        self.assertEqual(rows[0]["token_hash"], hash_token(token))
        self.assertEqual(self.store.get_user_by_token(token)["user_id"], self.user["user_id"])
        self.assertIsNone(self.store.get_user_by_token("not-a-token"))

    def test_expired_session_is_rejected_and_purged(self):
        token = self.store.create_session(self.user["user_id"])
        self._fetch(f"UPDATE {self.store.sessions_table} SET expires_at = NOW() - interval '1 second'")
        self.store._token_cache.clear()
        self.assertIsNone(self.store.get_user_by_token(token))
        self.assertEqual(self.store.purge_expired_sessions(), 1)

    def test_idle_session_slides_but_never_past_absolute_lifetime(self):
        token = self.store.create_session(self.user["user_id"])
        self._fetch(
            f"UPDATE {self.store.sessions_table} SET last_used_at = NOW() - interval '1 hour', "
            "created_at = NOW() - interval '119 minutes', expires_at = NOW() + interval '1 minute'"
        )
        self.store._token_cache.clear()
        self.assertIsNotNone(self.store.get_user_by_token(token))
        (row,) = self._fetch(
            f"SELECT expires_at <= created_at + interval '2 hours' AS capped, "
            f"expires_at > NOW() + interval '30 seconds' AS extended FROM {self.store.sessions_table}"
        )
        self.assertTrue(row["capped"])
        self.assertTrue(row["extended"])

    def test_logout_revokes_immediately_even_when_cached(self):
        token = self.store.create_session(self.user["user_id"])
        self.assertIsNotNone(self.store.get_user_by_token(token))
        self.store.delete_session(token)
        self.assertIsNone(self.store.get_user_by_token(token))

    def test_legacy_password_hash_is_upgraded_on_login(self):
        legacy = legacy_pbkdf2_hash("password123")
        self._fetch(f"UPDATE {self.store.table} SET password_hash = %s", (legacy,))
        email = self.user["email"]
        self.assertIsNotNone(self.store.authenticate_user(email, "password123"))
        (row,) = self._fetch(f"SELECT password_hash FROM {self.store.table}")
        self.assertTrue(row["password_hash"].startswith("scrypt$"))
        self.assertIsNone(self.store.authenticate_user(email, "wrong"))

    def test_schema_setup_runs_once_per_store(self):
        with mock.patch.object(
            PostgresAuthStore, "_create_schema", side_effect=lambda: setattr(self.store, "_initialized", True)
        ) as create:
            self.store._initialized = False
            self.store.ensure_schema()
            self.store.ensure_schema()
            self.assertEqual(create.call_count, 1)


if __name__ == "__main__":
    unittest.main()
