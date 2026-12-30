"""Background pipeline runner.

Drives the *existing* compiled LangGraph pipeline via ``.stream()`` and turns
each observed state transition into a Server-Sent-Event on the job's event log.
It does not modify any agent or the pipeline graph — it only observes progress
and stores the final state.

The pipeline is CPU/IO heavy and fully synchronous, so it runs in a dedicated
daemon thread. All cross-thread communication goes through the thread-safe
``JobManager`` (event log + condition variable), keeping the asyncio event loop
free to serve SSE and other requests.
"""

from __future__ import annotations

import logging
import threading
import traceback
import uuid
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any

# Importing config first bootstraps sys.path + cwd so the pipeline/agents import.
from api.config import get_settings
from api.services import report_store
from api.services.job_manager import JobManager
from api.services.job_scheduler import JobScheduler
from api.services.request_context import set_api_key_overrides, set_current_user_id
from api.services.result_builder import build_result
from api.utils.errors import new_error_id, public_error_message
from api.utils.serialization import EXCLUDED_HEAVY_STATE_KEYS

logger = logging.getLogger("api.pipeline_runner")

# Friendly agent labels streamed to the frontend.
_AGENT_LABELS = {
    "agent1": "Agent 1",
    "agent2": "Agent 2",
    "agent3": "Agent 3",
    "agent4": "Agent 4",
    "agent5": "Agent 5",
    "agent6": "Agent 6",
}


@lru_cache(maxsize=1)
def _get_pipeline():
    """Build & cache the compiled LangGraph pipeline once per process."""
    # Imported lazily so api.config path bootstrap runs beforehand.
    from pipeline import build_pipeline  # type: ignore

    logger.info("Compiling LangGraph pipeline (one-time).")
    return build_pipeline()


def _initial_state(csv_path: str, runtime_config: dict[str, Any] | None = None,
                   run_id: str | None = None, original_filename: str | None = None) -> dict[str, Any]:
    """Construct the GraphState seed exactly as pipeline.py does."""
    runtime_config = dict(runtime_config or {})
    return {
        "csv_path": csv_path,
        # Falls back to csv_path's own basename (the "<job_id>.csv" storage name) only
        # when no original upload filename is available, e.g. direct/CLI pipeline runs.
        "original_filename": original_filename or Path(csv_path).name,
        "raw_profile": {},
        "schema_blueprint": {},
        "_df_cache": None,
        "cleaned_df": None,
        "cleaned_csv_path": "",
        "scaling_params": {},
        "preprocessing_log": [],
        "analysis_config": runtime_config,
        "preprocessing_config": runtime_config.get("preprocessing_config", {}) or {},
        "preprocessing_profile": runtime_config.get("preprocessing_profile", "") or "",
        "dataset_domain": "",
        "data_quality": {},
        "column_ledger": {},
        "run_id": run_id or uuid.uuid4().hex[:12],
        "chart_specs": [],
        "stats": {},
        "chart_paths": [],
        "validation_report": {},
        "insight_facts": {},
        "insight_narrative": {},
        "report_path": "",
        "errors": [],
        "reliability": {},
    }


def maybe_start_rag_build(
    manager: JobManager, job_id: str, api_key_overrides: dict[str, Any] | None = None
) -> bool:
    """Start RAG indexing after analysis, when the RAG dependencies are enabled."""
    job = manager.get_job(job_id)
    settings = get_settings()
    has_openai_key = bool(settings.openai_api_key or (api_key_overrides or {}).get("openai"))
    if (
        job is None
        or job.status != "completed"
        or job.result is None
        or not job.csv_path
        or not settings.database_url
        or not has_openai_key
        or job.rag_status == "ready"
    ):
        return False

    from api.services.rag_service import start_rag_build

    return start_rag_build(manager, job, api_key_overrides=api_key_overrides)


class _MilestoneEmitter:
    """Translate observed GraphState transitions into ordered SSE events.

    Because ``pipeline.stream(stream_mode="values")`` yields the full state after
    each node, milestones are detected by field-presence. Each milestone is
    emitted at most once, and the *next* agent's "running" event is emitted right
    after the previous agent completes.
    """

    def __init__(self, manager: JobManager, job_id: str) -> None:
        self.manager = manager
        self.job_id = job_id
        self._done: set[str] = set()

    def _emit(self, event: str, **payload: Any) -> None:
        self.manager.append_event(self.job_id, {"event": event, **payload})

    def _once(self, key: str) -> bool:
        if key in self._done:
            return False
        self._done.add(key)
        return True

    def agent_running(self, node: str) -> None:
        if self._once(f"{node}:running"):
            self._emit("progress", agent=_AGENT_LABELS[node], status="running",
                       message=f"{_AGENT_LABELS[node]} started")

    def agent_completed(self, node: str) -> None:
        if self._once(f"{node}:completed"):
            self._emit("progress", agent=_AGENT_LABELS[node], status="completed",
                       message=f"{_AGENT_LABELS[node]} completed")

    def observe(self, state: dict[str, Any]) -> None:
        """Inspect a state snapshot and emit any newly-reached milestones."""
        # Agent 1 — structural profiling
        if state.get("raw_profile"):
            self.agent_completed("agent1")
            self.agent_running("agent2")
        # Agent 2 — semantic understanding
        if state.get("schema_blueprint") and len(state.get("schema_blueprint")):
            self.agent_completed("agent2")
            self.agent_running("agent3")
        # Agent 3 — preprocessing
        if state.get("cleaned_df") is not None:
            self.agent_completed("agent3")
            self.agent_running("agent4")
        # Agent 4 — statistics & visualization
        if state.get("stats"):
            self.agent_completed("agent4")
            if self._once("charts_generated"):
                self._emit("charts_generated", message="Charts generated",
                           detail={"count": len(state.get("chart_paths", []) or [])})
            self.agent_running("agent5")
        # Agent 5 — validation guardrail
        if state.get("validation_report"):
            self.agent_completed("agent5")
            report = state.get("validation_report", {}) or {}
            if self._once("validation_result"):
                if report.get("passed"):
                    self._emit("validation_passed", message="Validation passed",
                               detail={"score": report.get("overall_validation_score")})
                    self.agent_running("agent6")
                else:
                    self._emit("validation_failed", message="Validation failed",
                               detail={"score": report.get("overall_validation_score"),
                                       "issues": report.get("flagged_issues", [])})
        # Agent 6 — report generation
        if state.get("report_path"):
            self.agent_completed("agent6")
            if self._once("report_generated"):
                self._emit("report_generated", message="Report generated",
                           detail={"report_path": state.get("report_path")})


def _run(
    manager: JobManager,
    job_id: str,
    csv_path: str,
    runtime_config: dict[str, Any] | None = None,
    api_key_overrides: dict[str, Any] | None = None,
) -> None:
    """Blocking pipeline execution — intended to run inside a daemon thread.

    ``api_key_overrides`` (e.g. {"openai": "..."})
    is set as this thread's context right away — a new thread starts with no
    inherited context, so this must happen explicitly rather than relying on
    contextvar propagation from the request that launched it.
    """
    set_api_key_overrides(api_key_overrides)
    owner = manager.get_job(job_id)
    set_current_user_id(owner.user_id if owner else None)
    emitter = _MilestoneEmitter(manager, job_id)

    def _emit_cancelled() -> None:
        manager.append_event(job_id, {
            "event": "pipeline_cancelled",
            "status": "cancelled",
            "message": "Analysis cancelled.",
        })
        manager.set_cancelled(job_id)
        logger.info("Job %s cancelled by user.", job_id)

    try:
        if manager.is_cancel_requested(job_id):
            _emit_cancelled()
            return

        manager.set_status(job_id, "processing")
        manager.append_event(job_id, {"event": "pipeline_started", "message": "Pipeline started"})
        manager.append_event(job_id, {"event": "csv_loaded", "message": "CSV loaded",
                                      "detail": {"csv_path": csv_path}})

        pipeline = _get_pipeline()
        emitter.agent_running("agent1")

        job_for_filename = manager.get_job(job_id)
        final_state: dict[str, Any] = _initial_state(
            csv_path, runtime_config, run_id=job_id,
            original_filename=job_for_filename.filename if job_for_filename else None,
        )
        for snapshot in pipeline.stream(final_state, stream_mode="values"):
            final_state = snapshot
            emitter.observe(snapshot)
            # Cooperative cancellation: the currently-running agent has already
            # finished (LangGraph nodes are synchronous and can't be interrupted
            # mid-run), so this stops before the next one starts.
            if manager.is_cancel_requested(job_id):
                _emit_cancelled()
                return

        # Stamp a report-generation timestamp for the frontend (non-mutating).
        if final_state.get("report_path"):
            final_state = {
                **final_state,
                "report_generated_at": datetime.now(timezone.utc).isoformat(),
                # Local files do not survive a restart on every host, so keep a copy with the job.
                report_store.ARCHIVE_KEY: report_store.pack_file(
                    final_state["report_path"], get_settings().backend_dir
                ),
            }

        result = build_result(job_id, final_state, manager.get_job(job_id).filename if manager.get_job(job_id) else None)

        charts_dir = get_settings().charts_dir
        final_state = {**final_state, report_store.CHARTS_KEY: report_store.pack_charts(
            [chart["url"].removeprefix("/plots/") for chart in result["charts"]], charts_dir)}

        # Drop the raw/cleaned DataFrames now that build_result() has extracted
        # everything it needs from them. Nothing downstream reads these back —
        # RAG indexing re-reads job.csv_path from disk itself (see rag_service.py)
        # — but JobManager keeps every Job (including .state) resident in memory
        # for the life of the process, so leaving multi-MB DataFrames referenced
        # there is a real contributor to hitting Render's 512MB free-tier cap,
        # not a one-off spike.
        final_state = {k: v for k, v in final_state.items() if k not in EXCLUDED_HEAVY_STATE_KEYS}

        manager.set_result(job_id, final_state, final_state.get("errors", []) or [], result=result)
        maybe_start_rag_build(manager, job_id, api_key_overrides=api_key_overrides)

        pipeline_errors = final_state.get("errors", []) or []
        manager.append_event(job_id, {
            "event": "pipeline_finished",
            "message": "Pipeline finished",
            "detail": {
                "errors": pipeline_errors,
                "has_report": bool(final_state.get("report_path")),
                "result_ready": True,
            },
        })
        manager.append_event(job_id, {"event": "completed", "status": "done"})
        # Attach the built result to the job for the /result endpoint reuse.
        job = manager.get_job(job_id)
        if job is not None:
            job.state = final_state  # already set; keep for clarity
            job.result = result
        logger.info("Job %s completed (report=%s, errors=%d).",
                    job_id, bool(final_state.get("report_path")), len(pipeline_errors))

    except Exception as exc:  # noqa: BLE001 — never let a job crash the server
        # Full detail stays in the server log; clients only get a safe message + reference.
        error_id = new_error_id()
        logger.error("Job %s failed [ref %s]: %s\n%s", job_id, error_id, exc, traceback.format_exc())
        message = public_error_message(exc, error_id)
        manager.fail(job_id, message)
        manager.append_event(job_id, {
            "event": "pipeline_failed",
            "status": "failed",
            "message": message,
            "detail": {"error_id": error_id},
        })
    finally:
        manager.mark_finished(job_id)


_scheduler: JobScheduler | None = None
_scheduler_lock = threading.Lock()


def get_scheduler() -> JobScheduler:
    """Process-wide worker pool sized by ``API_MAX_CONCURRENT_JOBS``."""
    global _scheduler
    with _scheduler_lock:
        if _scheduler is None:
            _scheduler = JobScheduler(get_settings().max_concurrent_jobs)
        return _scheduler


def start_pipeline_job(
    manager: JobManager,
    job_id: str,
    csv_path: str,
    runtime_config: dict[str, Any] | None = None,
    api_key_overrides: dict[str, Any] | None = None,
) -> int:
    """Queue the pipeline for ``job_id``; returns how many jobs are ahead of it."""
    scheduler = get_scheduler()
    ahead = scheduler.submit(_run, manager, job_id, csv_path, runtime_config, api_key_overrides)
    if ahead > 0:
        manager.append_event(job_id, {
            "event": "queued",
            "message": f"Waiting for a free worker ({ahead} analysis ahead)"
            if ahead == 1 else f"Waiting for a free worker ({ahead} analyses ahead)",
            "detail": {"ahead": ahead},
        })
    return ahead
