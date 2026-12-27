"""Removal of a job's stored data: on-disk artifacts, RAG embeddings, and its record."""

from __future__ import annotations

import logging
import shutil
from typing import Any

logger = logging.getLogger("api.job_cleanup")


def delete_artifacts(job: Any, settings: Any) -> None:
    """Best-effort removal of every on-disk artifact belonging to a job.

    Covers the uploaded CSV (``uploads/{job_id}.csv``), per-job chart/report
    folders (``outputs/charts/<job_id>/``, ``outputs/reports/<job_id>/``,
    ``outputs/cleaned/<job_id>/``) and
    the flat chat charts named ``chat_<job_id[:8]>_*.png``.
    """
    upload = settings.uploads_dir / f"{job.job_id}.csv"
    upload.unlink(missing_ok=True)

    for directory in (
        settings.charts_dir / job.job_id,
        settings.reports_dir / job.job_id,
        settings.outputs_dir / "cleaned" / job.job_id,
    ):
        shutil.rmtree(directory, ignore_errors=True)

    prefix = f"chat_{job.job_id[:8]}_"
    for chat_chart in settings.charts_dir.glob(f"{prefix}*.png"):
        chat_chart.unlink(missing_ok=True)


def purge_job(job: Any, settings: Any, manager: Any) -> None:
    """Remove one job's artifacts, RAG embeddings, and stored record."""
    delete_artifacts(job, settings)

    try:
        from api.services.rag_service import delete_job_documents

        delete_job_documents(job.job_id)
    except Exception:  # noqa: BLE001 — embeddings live only when Postgres is configured
        logger.debug("RAG cleanup skipped for job %s", job.job_id)

    manager.delete_job(job.job_id)
    logger.info("Deleted job %s (file=%s)", job.job_id, job.filename)
