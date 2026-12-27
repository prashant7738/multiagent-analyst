import io
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from fastapi.testclient import TestClient

from api.app import app
from api.models.schemas import AuthUser
from api.routes import analysis as analysis_routes
from api.services import janitor
from api.services.file_store import FileJobStore
from api.services.job_manager import JobManager
from api.services.job_scheduler import JobScheduler


class TestJobScheduler(unittest.TestCase):
    def test_never_exceeds_worker_count_and_runs_everything(self):
        scheduler = JobScheduler(2)
        lock = threading.Lock()
        state = {"running": 0, "peak": 0, "done": 0}
        finished = threading.Event()

        def task():
            with lock:
                state["running"] += 1
                state["peak"] = max(state["peak"], state["running"])
            time.sleep(0.05)
            with lock:
                state["running"] -= 1
                state["done"] += 1
                if state["done"] == 6:
                    finished.set()

        for _ in range(6):
            scheduler.submit(task)

        self.assertTrue(finished.wait(5))
        self.assertEqual(state["peak"], 2)

    def test_submit_reports_jobs_ahead(self):
        scheduler = JobScheduler(1)
        release = threading.Event()
        started = threading.Event()

        def blocker():
            started.set()
            release.wait(5)

        self.assertEqual(scheduler.submit(blocker), 0)
        started.wait(2)
        self.assertEqual(scheduler.submit(lambda: None), 1)
        self.assertEqual(scheduler.submit(lambda: None), 2)
        self.assertEqual(scheduler.backlog, 3)
        release.set()

    def test_crashing_task_does_not_kill_the_worker(self):
        scheduler = JobScheduler(1)
        ran = threading.Event()

        def boom():
            raise RuntimeError("boom")

        scheduler.submit(boom)
        scheduler.submit(ran.set)
        self.assertTrue(ran.wait(2))


class TestManagerLifecycle(unittest.TestCase):
    def test_count_active_is_per_user_and_ignores_finished(self):
        manager = JobManager()
        a = manager.create_job(filename="a.csv", user_id="u1")
        manager.create_job(filename="b.csv", user_id="u1")
        manager.create_job(filename="c.csv", user_id="u2")
        manager.set_status(a.job_id, "processing")
        self.assertEqual(manager.count_active("u1"), 2)
        self.assertEqual(manager.count_active(), 3)
        manager.set_result(a.job_id, state={}, errors=[], result={})
        manager.mark_finished(a.job_id)
        self.assertEqual(manager.count_active("u1"), 1)

    def test_evict_finished_frees_memory_but_job_reloads_from_store(self):
        with tempfile.TemporaryDirectory() as tmp:
            manager = JobManager(FileJobStore(Path(tmp) / "jobs.json"))
            job = manager.create_job(filename="a.csv", user_id="u1")
            manager.set_result(job.job_id, state={"s": 1}, errors=[], result={"r": 1})
            manager.mark_finished(job.job_id)
            running = manager.create_job(filename="b.csv", user_id="u1")
            manager.set_status(running.job_id, "processing")
            job.updated_at = datetime.now(timezone.utc) - timedelta(hours=2)

            self.assertEqual(manager.evict_finished(3600), 1)
            self.assertNotIn(job.job_id, manager._jobs)
            self.assertIn(running.job_id, manager._jobs)
            self.assertEqual(manager.get_job(job.job_id).result, {"r": 1})

    def test_without_a_store_nothing_is_evicted(self):
        manager = JobManager()
        job = manager.create_job(filename="a.csv")
        manager.mark_finished(job.job_id)
        job.updated_at = datetime.now(timezone.utc) - timedelta(days=1)
        self.assertEqual(manager.evict_finished(1), 0)
        self.assertIsNotNone(manager.get_job(job.job_id))

    def test_orphaned_jobs_are_failed_after_restart_but_live_ones_are_not(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "jobs.json"
            before = JobManager(FileJobStore(path))
            orphan = before.create_job(filename="a.csv", user_id="u1")
            before.set_status(orphan.job_id, "processing")
            queued = before.create_job(filename="q.csv", user_id="u1")
            done = before.create_job(filename="d.csv", user_id="u1")
            before.set_result(done.job_id, state={}, errors=[], result={})
            before.mark_finished(done.job_id)

            after = JobManager(FileJobStore(path))
            live = after.create_job(filename="live.csv", user_id="u1")
            after.set_status(live.job_id, "processing")

            self.assertEqual(after.reconcile_orphans(), 2)
            for job_id in (orphan.job_id, queued.job_id):
                fixed = after.get_job(job_id)
                self.assertEqual(fixed.status, "failed")
                self.assertTrue(fixed.finished)
                self.assertIn("restart", fixed.error)
            self.assertEqual(after.get_job(done.job_id).status, "completed")
            self.assertEqual(after.get_job(live.job_id).status, "processing")
            self.assertEqual(after.reconcile_orphans(), 0)


class TestJanitor(unittest.TestCase):
    def _settings(self, root: Path, **overrides):
        values = dict(
            outputs_dir=root, uploads_dir=root / "uploads", charts_dir=root / "charts", reports_dir=root / "reports",
            job_ttl_seconds=3600, retention_days=0,
        )
        values.update(overrides)
        for key in ("uploads_dir", "charts_dir", "reports_dir"):
            values[key].mkdir(parents=True, exist_ok=True)
        return SimpleNamespace(**values)

    def test_retention_deletes_old_finished_jobs_and_their_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            settings = self._settings(root, retention_days=7)
            manager = JobManager(FileJobStore(root / "jobs.json"))
            old = manager.create_job(filename="old.csv", user_id="u1")
            recent = manager.create_job(filename="new.csv", user_id="u1")
            for job in (old, recent):
                manager.set_result(job.job_id, state={}, errors=[], result={})
                manager.mark_finished(job.job_id)
                (settings.uploads_dir / f"{job.job_id}.csv").write_text("a,b\n1,2\n")
            old.created_at = datetime.now(timezone.utc) - timedelta(days=8)

            report = janitor.run_once(manager, settings)

            self.assertEqual(report["retention_deleted"], 1)
            self.assertIsNone(manager.get_job(old.job_id))
            self.assertFalse((settings.uploads_dir / f"{old.job_id}.csv").exists())
            self.assertIsNotNone(manager.get_job(recent.job_id))
            self.assertTrue((settings.uploads_dir / f"{recent.job_id}.csv").exists())

    def test_retention_disabled_by_default(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = self._settings(Path(tmp))
            manager = JobManager(FileJobStore(Path(tmp) / "jobs.json"))
            job = manager.create_job(filename="old.csv")
            manager.mark_finished(job.job_id)
            job.created_at = datetime.now(timezone.utc) - timedelta(days=400)
            self.assertEqual(janitor.run_once(manager, settings)["retention_deleted"], 0)

    def test_a_failing_step_does_not_stop_the_others(self):
        manager = mock.Mock()
        manager.reconcile_orphans.side_effect = RuntimeError("db down")
        manager.evict_finished.return_value = 3
        manager.list_jobs.return_value = []
        auth_store = mock.Mock()
        auth_store.purge_expired_sessions.return_value = 4

        report = janitor.run_once(manager, SimpleNamespace(job_ttl_seconds=1, retention_days=0), auth_store)

        self.assertEqual(report["evicted"], 3)
        self.assertEqual(report["sessions_purged"], 4)
        self.assertEqual(report["orphans_failed"], 0)


class TestAnalyzeLimits(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.manager = JobManager()
        self.settings = SimpleNamespace(
            database_url=None,
            allowed_extensions={".csv"},
            max_upload_bytes=1024 * 1024,
            uploads_dir=Path(self.tmp.name),
            max_active_jobs_per_user=2,
            max_concurrent_jobs=2,
            max_queued_jobs=1,
        )
        self.user = AuthUser(user_id="u1", name="N", email="n@example.com", created_at=datetime.now(timezone.utc))
        app.dependency_overrides[analysis_routes.get_settings] = lambda: self.settings
        app.dependency_overrides[analysis_routes.get_job_manager] = lambda: self.manager
        app.dependency_overrides[analysis_routes.get_current_user] = lambda: self.user
        self.started = []
        patcher = mock.patch.object(
            analysis_routes, "start_pipeline_job", side_effect=lambda *a, **k: self.started.append(a[1]) or 0
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        self.client = TestClient(app)

    def tearDown(self):
        app.dependency_overrides.clear()
        self.tmp.cleanup()

    def _upload(self, content: bytes = b"a,b\n1,2\n", name="data.csv"):
        return self.client.post("/api/analyze", files={"file": (name, io.BytesIO(content), "text/csv")})

    def test_user_is_capped_at_max_active_jobs(self):
        self.assertEqual(self._upload().status_code, 202)
        self.assertEqual(self._upload().status_code, 202)
        blocked = self._upload()
        self.assertEqual(blocked.status_code, 429)
        self.assertEqual(len(self.started), 2)

    def test_finishing_a_job_frees_a_slot(self):
        first = self._upload().json()["job_id"]
        self._upload()
        self.manager.set_result(first, state={}, errors=[], result={})
        self.manager.mark_finished(first)
        self.assertEqual(self._upload().status_code, 202)

    def test_full_queue_turns_new_uploads_away_with_retry_after(self):
        for owner in ("a", "b", "c"):
            self.manager.create_job(filename="x.csv", user_id=owner)
        resp = self._upload()
        self.assertEqual(resp.status_code, 503)
        self.assertIn("Retry-After", resp.headers)
        self.assertEqual(self.started, [])

    def test_binary_upload_is_rejected_and_not_left_on_disk(self):
        for payload in (b"PK\x03\x04rest-of-xlsx", b"a,b\n\x00\x01\x02\n"):
            resp = self._upload(payload)
            self.assertEqual(resp.status_code, 415)
        self.assertEqual(list(Path(self.tmp.name).iterdir()), [])
        self.assertEqual(self.started, [])
        self.assertEqual(self.manager.count_active(), 0)


if __name__ == "__main__":
    unittest.main()
