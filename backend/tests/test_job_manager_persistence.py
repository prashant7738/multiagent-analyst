import tempfile
import unittest
from pathlib import Path

from api.services.file_store import FileJobStore
from api.services.job_manager import JobManager


class RecordingStore(FileJobStore):
    """FileJobStore that records which write paths the manager uses."""

    def __init__(self, path):
        super().__init__(path)
        self.full_saves = 0
        self.field_updates: list[set[str]] = []
        self.event_appends = 0
        self.list_calls: list[str | None] = []

    def save_job(self, record):
        self.full_saves += 1
        super().save_job(record)

    def update_job_fields(self, job_id, fields):
        self.field_updates.append(set(fields))
        super().update_job_fields(job_id, fields)

    def append_job_event(self, job_id, event, progress, updated_at):
        self.event_appends += 1
        super().append_job_event(job_id, event, progress, updated_at)

    def list_job_summaries(self, user_id=None):
        self.list_calls.append(user_id)
        return super().list_job_summaries(user_id)


class TestListJobsKeepsLiveObjects(unittest.TestCase):
    def test_list_jobs_returns_same_instance_for_running_job(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            manager = JobManager(RecordingStore(Path(tmpdir) / "jobs.json"))
            job = manager.create_job(filename="a.csv", user_id="u1")
            manager.set_status(job.job_id, "processing")
            condition = job.condition

            listed = manager.list_jobs(user_id="u1")

            self.assertEqual(len(listed), 1)
            self.assertIs(listed[0], job)
            self.assertIs(manager.get_job(job.job_id), job)
            self.assertIs(manager.get_job(job.job_id).condition, condition)

    def test_list_jobs_is_scoped_to_owner(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            store = RecordingStore(Path(tmpdir) / "jobs.json")
            manager = JobManager(store)
            mine = manager.create_job(filename="mine.csv", user_id="u1")
            manager.create_job(filename="theirs.csv", user_id="u2")

            fresh = JobManager(RecordingStore(Path(tmpdir) / "jobs.json"))
            listed = fresh.list_jobs(user_id="u1")

            self.assertEqual([j.job_id for j in listed], [mine.job_id])
            self.assertEqual(fresh._store.list_calls, ["u1"])

    def test_store_summaries_exclude_heavy_documents(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            store = RecordingStore(Path(tmpdir) / "jobs.json")
            manager = JobManager(store)
            job = manager.create_job(filename="a.csv", user_id="u1")
            manager.set_result(job.job_id, state={"big": "x" * 100}, errors=[], result={"r": 1})
            manager.append_event(job.job_id, {"event": "progress", "agent": "Agent 1", "status": "running"})

            summaries = store.list_job_summaries("u1")

            self.assertEqual(len(summaries), 1)
            for heavy in ("state", "result", "events", "chat_history"):
                self.assertNotIn(heavy, summaries[0])

    def test_summary_job_is_loaded_lazily_with_full_data_on_get(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "jobs.json"
            manager = JobManager(RecordingStore(path))
            job = manager.create_job(filename="a.csv", user_id="u1")
            manager.set_result(job.job_id, state={"foo": "bar"}, errors=[], result={"answer": "ok"})

            fresh = JobManager(RecordingStore(path))
            summary = fresh.list_jobs(user_id="u1")[0]
            self.assertIsNone(summary.result)

            full = fresh.get_job(job.job_id)
            self.assertEqual(full.result["answer"], "ok")


class TestTargetedPersistence(unittest.TestCase):
    def test_only_creation_does_a_full_save(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            store = RecordingStore(Path(tmpdir) / "jobs.json")
            manager = JobManager(store)
            job = manager.create_job(filename="a.csv", user_id="u1")
            manager.set_status(job.job_id, "processing")
            manager.append_event(job.job_id, {"event": "progress", "agent": "Agent 1", "status": "running"})
            manager.set_result(job.job_id, state={"s": 1}, errors=[], result={"r": 1})
            manager.set_rag_progress(job.job_id, "embedding", embedded=5, total=10)
            manager.add_chat_messages(job.job_id, [{"role": "user", "content": "hi"}])
            manager.mark_finished(job.job_id)

            self.assertEqual(store.full_saves, 1)
            self.assertEqual(store.event_appends, 1)

    def test_rag_progress_and_chat_updates_do_not_rewrite_state(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            store = RecordingStore(Path(tmpdir) / "jobs.json")
            manager = JobManager(store)
            job = manager.create_job(filename="a.csv", user_id="u1")
            manager.set_result(job.job_id, state={"s": 1}, errors=[], result={"r": 1})
            store.field_updates.clear()

            manager.set_rag_progress(job.job_id, "embedding", embedded=1, total=2)
            manager.add_chat_messages(job.job_id, [{"role": "user", "content": "hi"}])
            manager.mark_finished(job.job_id)

            for columns in store.field_updates:
                self.assertFalse({"state", "result", "events"} & columns, columns)

    def test_events_survive_reload(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "jobs.json"
            manager = JobManager(RecordingStore(path))
            job = manager.create_job(filename="a.csv", user_id="u1")
            manager.append_event(job.job_id, {"event": "progress", "agent": "Agent 1", "status": "running"})
            manager.append_event(job.job_id, {"event": "progress", "agent": "Agent 1", "status": "done"})

            fresh = JobManager(RecordingStore(path)).get_job(job.job_id)

            self.assertEqual(len(fresh.events), 2)
            self.assertEqual(fresh.progress["Agent 1"], "done")


if __name__ == "__main__":
    unittest.main()
