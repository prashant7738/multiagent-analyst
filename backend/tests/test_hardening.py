import os
import unittest
from datetime import datetime, timezone
from unittest import mock

import pandas as pd
from fastapi import FastAPI
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.testclient import TestClient

from api.app import app
from api.config import Settings
from api.middleware.security_headers import SecurityHeadersMiddleware
from api.models.schemas import AuthUser
from api.routes import jobs as jobs_routes
from api.routes.auth import get_auth_store
from api.services import pipeline_runner
from api.services.job_manager import JobManager
from api.utils.errors import public_error_message

SECRET = "postgresql://admin:hunter2@db.internal/prod /srv/app/secret.py"


class TestPublicErrorMessages(unittest.TestCase):
    def test_unknown_errors_are_generic_with_reference(self):
        message = public_error_message(RuntimeError(SECRET), "abc12345")
        self.assertIn("abc12345", message)
        self.assertNotIn("hunter2", message)
        self.assertNotIn("/srv/app", message)

    def test_known_errors_get_friendly_messages(self):
        self.assertIn("CSV", public_error_message(pd.errors.EmptyDataError("No columns to parse")))
        self.assertIn("CSV", public_error_message(pd.errors.ParserError("Error tokenizing data. C error")))
        self.assertIn("too large", public_error_message(MemoryError()))

    def test_budget_errors_keep_their_user_facing_text(self):
        from api.services.usage_budget import BudgetExceededError

        exc = BudgetExceededError("user", "Your monthly AI budget is used up.")
        self.assertEqual(public_error_message(exc), "Your monthly AI budget is used up.")


class TestPipelineFailuresDoNotLeak(unittest.TestCase):
    def test_failed_job_exposes_reference_not_internals_and_logs_the_traceback(self):
        manager = JobManager()
        job = manager.create_job(filename="a.csv", user_id="u1")

        with mock.patch.object(pipeline_runner, "_get_pipeline", side_effect=RuntimeError(SECRET)):
            with self.assertLogs("api.pipeline_runner", level="ERROR") as logs:
                pipeline_runner._run(manager, job.job_id, "x.csv")

        failed = manager.get_job(job.job_id)
        self.assertEqual(failed.status, "failed")
        self.assertNotIn("hunter2", failed.error)

        event = next(e for e in failed.events if e["event"] == "pipeline_failed")
        self.assertNotIn("traceback", event.get("detail", {}))
        self.assertNotIn("hunter2", str(failed.events))
        error_id = event["detail"]["error_id"]
        self.assertIn(error_id, failed.error)

        log_text = "\n".join(logs.output)
        self.assertIn(error_id, log_text)
        self.assertIn("hunter2", log_text)  # the operator still gets the full detail
        self.assertIn("Traceback", log_text)


class TestHttpErrorHandling(unittest.TestCase):
    def tearDown(self):
        app.dependency_overrides.clear()

    def test_unhandled_500_hides_the_exception_text(self):
        def exploding_manager():
            raise RuntimeError(SECRET)

        app.dependency_overrides[jobs_routes.get_job_manager] = exploding_manager
        app.dependency_overrides[jobs_routes.get_current_user] = lambda: AuthUser(
            user_id="u1", name="N", email="n@example.com", created_at=datetime.now(timezone.utc)
        )
        with self.assertLogs("api.app", level="ERROR"):
            resp = TestClient(app, raise_server_exceptions=False).get("/api/jobs")

        self.assertEqual(resp.status_code, 500)
        self.assertNotIn("hunter2", resp.text)
        self.assertIn("reference", resp.json()["detail"])

    def test_validation_errors_do_not_echo_or_log_submitted_passwords(self):
        # Without a database, signup would answer 503 before it validates anything.
        with mock.patch.dict(app.dependency_overrides, {get_auth_store: lambda: mock.Mock()}), \
                self.assertLogs("api.app", level="WARNING") as logs:
            resp = TestClient(app).post(
                "/api/auth/signup", json={"name": "N", "email": "n@example.com", "password": "short1"}
            )
        self.assertEqual(resp.status_code, 422)
        self.assertNotIn("short1", resp.text)
        self.assertNotIn("short1", "\n".join(logs.output))


class TestCorsConfiguration(unittest.TestCase):
    def _settings(self, **env):
        base = {"APP_ENV": "development", "API_CORS_ORIGINS": ""}
        base.update(env)
        with mock.patch.dict(os.environ, base):
            return Settings()

    def test_development_defaults_to_local_frontend_origins_not_wildcard(self):
        settings = self._settings()
        self.assertNotIn("*", settings.cors_origins)
        self.assertIn("http://localhost:5173", settings.cors_origins)

    def test_production_requires_explicit_origins(self):
        with self.assertRaises(RuntimeError):
            self._settings(APP_ENV="production")

    def test_production_rejects_wildcard(self):
        with self.assertRaises(RuntimeError):
            self._settings(APP_ENV="production", API_CORS_ORIGINS="*")

    def test_production_accepts_explicit_origins_and_normalizes_trailing_slash(self):
        settings = self._settings(
            APP_ENV="production", API_CORS_ORIGINS="https://app.example.com/, https://b.example.com"
        )
        self.assertEqual(settings.cors_origins, ["https://app.example.com", "https://b.example.com"])
        self.assertTrue(settings.is_production)

    def test_preflight_allows_known_origin_only(self):
        client = TestClient(app)
        headers = {"Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": "authorization"}

        ok = client.options("/api/analyze", headers={**headers, "Origin": "http://localhost:5173"})
        self.assertEqual(ok.headers.get("access-control-allow-origin"), "http://localhost:5173")
        self.assertNotIn("access-control-allow-credentials", ok.headers)

        evil = client.options("/api/analyze", headers={**headers, "Origin": "https://evil.example"})
        self.assertNotIn("access-control-allow-origin", evil.headers)

    def test_unlisted_header_is_not_allowed(self):
        resp = TestClient(app).options(
            "/api/analyze",
            headers={
                "Origin": "http://localhost:5173",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "x-custom-secret",
            },
        )
        self.assertEqual(resp.status_code, 400)


class TestSecurityHeaders(unittest.TestCase):
    def setUp(self):
        mini = FastAPI()

        @mini.get("/api/data")
        def data():
            return JSONResponse({"ok": True})

        @mini.get("/api/stream")
        def stream():
            return StreamingResponse(
                iter([b"data: 1\n\n"]), media_type="text/event-stream", headers={"Cache-Control": "no-cache"}
            )

        @mini.get("/plots/x")
        def plot():
            return JSONResponse({}, headers={"Cache-Control": "private, max-age=3600"})

        mini.add_middleware(SecurityHeadersMiddleware, hsts=True)
        self.client = TestClient(mini)

    def test_baseline_headers_everywhere(self):
        resp = self.client.get("/api/data")
        self.assertEqual(resp.headers["x-content-type-options"], "nosniff")
        self.assertEqual(resp.headers["referrer-policy"], "no-referrer")
        self.assertEqual(resp.headers["x-frame-options"], "DENY")
        self.assertIn("max-age", resp.headers["strict-transport-security"])

    def test_api_responses_are_not_cacheable_but_existing_cache_headers_win(self):
        self.assertEqual(self.client.get("/api/data").headers["cache-control"], "no-store")
        self.assertEqual(self.client.get("/api/stream").headers["cache-control"], "no-cache")
        self.assertEqual(self.client.get("/plots/x").headers["cache-control"], "private, max-age=3600")

    def test_streaming_body_is_intact(self):
        self.assertEqual(self.client.get("/api/stream").text, "data: 1\n\n")

    def test_hsts_only_when_enabled(self):
        mini = FastAPI()

        @mini.get("/")
        def root():
            return {}

        mini.add_middleware(SecurityHeadersMiddleware, hsts=False)
        self.assertNotIn("strict-transport-security", TestClient(mini).get("/").headers)


if __name__ == "__main__":
    unittest.main()
