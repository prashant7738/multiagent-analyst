"""Background housekeeping: memory eviction, retention, and expired-session cleanup."""

from __future__ import annotations

import logging
import threading
from datetime import datetime, timedelta, timezone
from typing import Any

logger = logging.getLogger("api.janitor")


def run_once(manager: Any, settings: Any, auth_store: Any | None = None) -> dict[str, int]:
    """One housekeeping pass. Each step is isolated so one failure doesn't skip the rest."""
    report = {"evicted": 0, "retention_deleted": 0, "sessions_purged": 0, "orphans_failed": 0}

    def _step(name: str, fn) -> int:
        try:
            return int(fn() or 0)
        except Exception:  # noqa: BLE001
            logger.warning("Janitor step %r failed", name, exc_info=True)
            return 0

    report["orphans_failed"] = _step("reconcile", manager.reconcile_orphans)
    report["retention_deleted"] = _step("retention", lambda: _apply_retention(manager, settings))
    report["evicted"] = _step("evict", lambda: manager.evict_finished(settings.job_ttl_seconds))
    if auth_store is not None:
        report["sessions_purged"] = _step("sessions", auth_store.purge_expired_sessions)
    return report


def _apply_retention(manager: Any, settings: Any) -> int:
    """Delete finished jobs (record, files, embeddings) older than ``retention_days``."""
    days = getattr(settings, "retention_days", 0)
    if not days or days <= 0:
        return 0
    from api.services.job_cleanup import purge_job

    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    purged = 0
    for job in manager.list_jobs():
        if job.finished and job.created_at < cutoff:
            purge_job(job, settings, manager)
            purged += 1
    return purged


class Janitor:
    def __init__(self, manager: Any, settings: Any, auth_store: Any | None, interval_seconds: float) -> None:
        self._manager = manager
        self._settings = settings
        self._auth_store = auth_store
        self._interval = interval_seconds
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread is not None:
            return
        self._thread = threading.Thread(target=self._loop, name="janitor", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _loop(self) -> None:
        while not self._stop.wait(self._interval):
            report = run_once(self._manager, self._settings, self._auth_store)
            if any(report.values()):
                logger.info("Janitor pass: %s", report)
