import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

from fastapi.testclient import TestClient

from api.app import app
from api.models.schemas import AuthUser
from api.routes import analysis as analysis_routes
from api.routes import auth as auth_routes
from api.routes import chat as chat_routes
from api.routes import reports as reports_routes
from api.services import tickets
from api.services.job_manager import JobManager


def _user(user_id: str) -> AuthUser:
    return AuthUser(user_id=user_id, name="N", email=f"{user_id}@example.com", created_at=datetime.now(timezone.utc))


class TestTicketPrimitives(unittest.TestCase):
    def test_valid_ticket_verifies(self):
        ticket = tickets.issue("stream:abc", 60)
        self.assertTrue(tickets.verify("stream:abc", ticket))

    def test_scope_is_bound(self):
        ticket = tickets.issue("stream:abc", 60)
        self.assertFalse(tickets.verify("stream:other", ticket))
        self.assertFalse(tickets.verify("plot:abc", ticket))

    def test_expired_ticket_is_rejected(self):
        ticket = tickets.issue("plot:x.png", 60, now=1_000)
        self.assertTrue(tickets.verify("plot:x.png", ticket, now=1_059))
        self.assertFalse(tickets.verify("plot:x.png", ticket, now=1_061))

    def test_tampering_is_rejected(self):
        expires, _, sig = tickets.issue("plot:x.png", 60).partition(".")
        self.assertFalse(tickets.verify("plot:x.png", f"{int(expires) + 99999}.{sig}"))
        self.assertFalse(tickets.verify("plot:x.png", f"{expires}.{sig[:-2]}AA"))
        for junk in (None, "", "garbage", "abc.def", "."):
            self.assertFalse(tickets.verify("plot:x.png", junk))

    def test_sign_plot_urls_walks_nested_structures_only_touching_plot_urls(self):
        payload = {
            "charts": [{"name": "a.png", "url": "/plots/job1/a.png"}],
            "note": "see /plots/job1/a.png for more",
            "n": 3,
        }
        signed = tickets.sign_plot_urls(payload)
        url = signed["charts"][0]["url"]
        parsed = urlparse(url)
        self.assertEqual(parsed.path, "/plots/job1/a.png")
        self.assertTrue(tickets.verify("plot:job1/a.png", parse_qs(parsed.query)["sig"][0]))
        self.assertEqual(signed["note"], payload["note"])
        self.assertEqual(signed["n"], 3)
        self.assertEqual(payload["charts"][0]["url"], "/plots/job1/a.png")  # input untouched

    def test_legacy_flat_url_is_repointed_to_per_job_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            charts = Path(tmp)
            (charts / "job9").mkdir()
            (charts / "job9" / "old.png").write_bytes(b"png")
            signed = tickets.sign_plot_url("/plots/old.png", charts, "job9")
            self.assertEqual(urlparse(signed).path, "/plots/job9/old.png")


class _Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.charts = root / "charts"
        (self.charts / "job1").mkdir(parents=True)
        (self.charts / "job1" / "a.png").write_bytes(b"\x89PNG fake")
        (root / "secret.png").write_bytes(b"outside")
        self.settings = SimpleNamespace(charts_dir=self.charts, database_url=None)
        self.manager = JobManager()
        self.current = _user("u1")
        app.dependency_overrides[reports_routes.get_settings] = lambda: self.settings
        app.dependency_overrides[chat_routes.get_settings] = lambda: self.settings
        app.dependency_overrides[analysis_routes.get_settings] = lambda: self.settings
        app.dependency_overrides[analysis_routes.get_job_manager] = lambda: self.manager
        app.dependency_overrides[chat_routes.get_job_manager] = lambda: self.manager
        app.dependency_overrides[auth_routes.get_current_user] = lambda: self.current
        app.dependency_overrides[auth_routes.get_optional_user] = lambda: self.optional
        self.optional = None
        self.client = TestClient(app)

    def tearDown(self):
        app.dependency_overrides.clear()
        self.tmp.cleanup()


class TestPlotsRoute(_Base):
    def _sig(self, path):
        return tickets.issue(tickets.plot_scope(path), 60)

    def test_plot_without_signature_is_unauthorized(self):
        self.assertEqual(self.client.get("/plots/job1/a.png").status_code, 401)

    def test_plot_with_valid_signature_is_served(self):
        resp = self.client.get(f"/plots/job1/a.png?sig={self._sig('job1/a.png')}")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.headers["content-type"], "image/png")

    def test_signature_for_another_chart_is_rejected(self):
        resp = self.client.get(f"/plots/job1/a.png?sig={self._sig('job2/a.png')}")
        self.assertEqual(resp.status_code, 401)

    def test_expired_signature_is_rejected(self):
        old = tickets.issue(tickets.plot_scope("job1/a.png"), -5)
        self.assertEqual(self.client.get(f"/plots/job1/a.png?sig={old}").status_code, 401)

    def test_traversal_is_still_blocked_even_with_a_valid_signature(self):
        path = "../secret.png"
        resp = self.client.get(f"/plots/{path}?sig={self._sig(path)}")
        self.assertIn(resp.status_code, {400, 404})


class TestStreamAccess(_Base):
    def _finished_job(self, user_id="u1"):
        job = self.manager.create_job(filename="a.csv", user_id=user_id)
        self.manager.mark_finished(job.job_id)
        return job

    def test_stream_without_credentials_is_unauthorized(self):
        job = self._finished_job()
        self.assertEqual(self.client.get(f"/api/analyze/{job.job_id}/stream").status_code, 401)

    def test_ticket_endpoint_returns_working_ticket_for_owner(self):
        job = self._finished_job()
        resp = self.client.post(f"/api/analyze/{job.job_id}/ticket")
        self.assertEqual(resp.status_code, 200)
        ticket = resp.json()["data"]["ticket"] if "data" in resp.json() else resp.json()["ticket"]

        stream = self.client.get(f"/api/analyze/{job.job_id}/stream?ticket={ticket}")
        self.assertEqual(stream.status_code, 200)
        self.assertEqual(stream.headers["content-type"].split(";")[0], "text/event-stream")

    def test_ticket_for_one_job_does_not_open_another(self):
        mine = self._finished_job()
        other = self._finished_job()
        ticket = tickets.issue(tickets.stream_scope(mine.job_id), 60)
        resp = self.client.get(f"/api/analyze/{other.job_id}/stream?ticket={ticket}")
        self.assertEqual(resp.status_code, 401)

    def test_cannot_mint_ticket_for_someone_elses_job(self):
        theirs = self._finished_job(user_id="u2")
        self.assertEqual(self.client.post(f"/api/analyze/{theirs.job_id}/ticket").status_code, 404)

    def test_bearer_user_may_stream_their_own_job_but_not_others(self):
        mine = self._finished_job("u1")
        theirs = self._finished_job("u2")
        self.optional = _user("u1")
        self.assertEqual(self.client.get(f"/api/analyze/{mine.job_id}/stream").status_code, 200)
        self.assertEqual(self.client.get(f"/api/analyze/{theirs.job_id}/stream").status_code, 404)


class TestResponsesCarrySignedChartUrls(_Base):
    def test_result_endpoint_signs_chart_urls(self):
        job = self.manager.create_job(filename="a.csv", user_id="u1")
        self.manager.set_result(
            job.job_id, state={"x": 1}, errors=[],
            result={"charts": [{"name": "a.png", "url": "/plots/job1/a.png"}]},
        )
        body = self.client.get(f"/api/analyze/{job.job_id}/result").json()
        data = body.get("data", body)
        url = data["charts"][0]["url"]

        self.assertEqual(self.client.get(url).status_code, 200)
        self.assertEqual(self.client.get("/plots/job1/a.png").status_code, 401)

    def test_chat_history_signs_chart_urls_without_mutating_storage(self):
        job = self.manager.create_job(filename="a.csv", user_id="u1")
        self.manager.add_chat_messages(
            job.job_id,
            [{"role": "assistant", "content": "here", "chart": {"name": "a.png", "url": "/plots/job1/a.png"}}],
        )
        history = self.client.get(f"/api/analyze/{job.job_id}/chat").json()
        self.assertIn("sig=", history[0]["chart"]["url"])
        self.assertEqual(self.manager.get_job(job.job_id).chat_history[0]["chart"]["url"], "/plots/job1/a.png")


class TestSessionTokenNotAcceptedInUrl(unittest.TestCase):
    def test_query_token_is_not_an_auth_method(self):
        from fastapi import HTTPException

        class Store:
            def get_user_by_token(self, token):
                raise AssertionError("must not be consulted")

        with self.assertRaises(HTTPException) as ctx:
            auth_routes.get_current_user(authorization=None, store=Store())
        self.assertEqual(ctx.exception.status_code, 401)

        client = TestClient(app)
        app.dependency_overrides[auth_routes.get_auth_store] = lambda: Store()
        try:
            self.assertEqual(client.get("/api/jobs?token=abc").status_code, 401)
        finally:
            app.dependency_overrides.clear()


if __name__ == "__main__":
    unittest.main()
