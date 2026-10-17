"""POST /api/health/test-llm tests the signed-in user's saved OpenAI key."""

import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from fastapi.testclient import TestClient

from api.app import app
from api.models.schemas import AuthUser
from api.routes import health
from api.routes.auth import get_optional_user


class TestTestLlmEndpoint(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        health._health_cache.clear()

    def tearDown(self):
        app.dependency_overrides.pop(get_optional_user, None)
        health._health_cache.clear()

    def test_anonymous_tests_shared_key_and_caches(self):
        app.dependency_overrides[get_optional_user] = lambda: None
        with patch.object(health, "_check_openai_health", return_value="healthy") as openai, \
             patch.object(health, "_check_database_health", return_value="healthy"):
            r = self.client.post("/api/health/test-llm")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["llm"]["openai"], "healthy")
        openai.assert_called_once_with(None)               # shared key path
        self.assertIn("openai", health._health_cache)       # shared result IS cached

    def test_signed_in_user_tests_saved_key_and_skips_cache(self):
        app.dependency_overrides[get_optional_user] = lambda: AuthUser(
            user_id="u1", email="u@x.com", name="U",
            created_at=datetime.now(timezone.utc),
        )
        with patch.object(health, "_saved_user_keys", return_value={"openai_api_key": "sk-mine"}), \
             patch.object(health, "_check_openai_health", return_value="healthy") as openai, \
             patch.object(health, "_check_database_health", return_value="healthy"):
            r = self.client.post("/api/health/test-llm")
        self.assertEqual(r.status_code, 200)
        openai.assert_called_once_with("sk-mine")          # user's own key
        # personalized result must NOT leak into the public /api/health cache
        self.assertNotIn("openai", health._health_cache)
        self.assertIn("database", health._health_cache)   # db has no per-user variant


if __name__ == "__main__":
    unittest.main()
