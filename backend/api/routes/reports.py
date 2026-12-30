"""Report download and chart-serving routes."""

from __future__ import annotations

import logging
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import FileResponse, Response

from api.config import Settings, get_settings
from api.models.schemas import AuthUser
from api.routes.auth import get_current_user
from api.services import report_store, tickets
from api.services.job_manager import JobManager, get_job_manager

try:
    from weasyprint import HTML as WeasyHTML
    HAS_WEASYPRINT = True
except (ImportError, OSError):
    # OSError (not just ImportError) is WeasyPrint's actual failure mode when
    # its native Cairo/Pango/GDK-Pixbuf libraries aren't installed on the host
    # — common on minimal Python-only deployment images. Falling back to HTML
    # export (see download_report below) keeps reports working either way.
    HAS_WEASYPRINT = False

logger = logging.getLogger("api.reports")

router = APIRouter(tags=["reports"])


def _resolve_within(base: Path, candidate: Path) -> Path:
    """Resolve ``candidate`` and ensure it stays inside ``base`` (no traversal)."""
    base = base.resolve()
    resolved = (candidate if candidate.is_absolute() else base / candidate).resolve()
    if base not in resolved.parents and resolved != base:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid path.")
    return resolved


@router.get("/api/report/{job_id}", response_model=None)
def download_report(
    job_id: str,
    format: str = Query("html", pattern="^(html|pdf)$"),
    settings: Settings = Depends(get_settings),
    manager: JobManager = Depends(get_job_manager),
    user: AuthUser = Depends(get_current_user),
) -> Response:
    """Download the Agent 6 report in HTML or PDF format.

    Query parameters:
    - format: 'html' or 'pdf' (default: 'html')

    Uses the files written by the run when they still exist, otherwise the copy
    stored with the job. A PDF that cannot be made is sent as HTML instead.
    """
    job = manager.get_job(job_id)
    if job is None or job.user_id != user.user_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Unknown job_id: {job_id}")

    state = job.state or {}
    report_path = state.get("report_path")
    if not report_path:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No report was made for this analysis because its checks did not pass.",
        )

    resolved = Path(report_path)
    if not resolved.is_absolute():
        resolved = (settings.backend_dir / report_path).resolve()
    html_path = resolved.with_suffix(".html")
    name = f"insight_report_{job_id[:8]}"

    if format == "pdf" and resolved.suffix.lower() == ".pdf" and resolved.exists():
        return FileResponse(path=resolved, media_type="application/pdf", filename=f"{name}.pdf")
    if format == "html" and html_path.exists():
        return FileResponse(path=html_path, media_type="text/html", filename=f"{name}.html")

    # The file is gone (hosts may clear local files on restart) or a PDF must be made.
    html = html_path.read_text(encoding="utf-8") if html_path.exists() else report_store.unpack(
        state.get(report_store.ARCHIVE_KEY)
    )
    if html is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="This report is no longer stored on the server. Upload the file again to make a new one.",
        )

    if format == "pdf" and HAS_WEASYPRINT:
        try:
            return _attachment(WeasyHTML(string=html).write_pdf(), "application/pdf", f"{name}.pdf")
        except Exception:  # noqa: BLE001 — the HTML version is still a complete report
            logger.warning("PDF conversion failed for job %s; sending HTML instead.", job_id, exc_info=True)
    return _attachment(html.encode("utf-8"), "text/html", f"{name}.html")


def _attachment(content: bytes, media_type: str, filename: str) -> Response:
    return Response(
        content=content, media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/plots/{file_path:path}")
def get_plot(
    file_path: str,
    sig: str | None = Query(default=None),
    settings: Settings = Depends(get_settings),
    manager: JobManager = Depends(get_job_manager),
) -> Response:
    """Serve a generated chart PNG from the charts directory, or the copy stored with its job.

    Charts may live flat in ``outputs/charts`` or in per-job subfolders
    (``outputs/charts/<job_id>/…``); both resolve here. ``<img>`` tags can't send
    an ``Authorization`` header, so access requires the signed, expiring ``sig``
    the API attaches to chart URLs it returns to the owner (see ``api.services.tickets``).
    Path traversal is rejected via :func:`_resolve_within`.
    """
    if not tickets.verify(tickets.plot_scope(file_path), sig):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing or expired chart link.")
    if not file_path or file_path.strip(".") in {"", "."}:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid path.")
    if "\\" in file_path or ".." in file_path:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid filename.")

    resolved = _resolve_within(settings.charts_dir, Path(file_path))
    headers = {"Cache-Control": "private, max-age=3600", "X-Content-Type-Options": "nosniff"}
    if resolved.is_file():
        return FileResponse(path=resolved, media_type="image/png", headers=headers)

    # Hosts may clear local files on restart. Charts live in a folder named after their job.
    job = manager.get_job(file_path.split("/", 1)[0]) if "/" in file_path else None
    image = report_store.unpack_chart(job.state, file_path) if job else None
    if image is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Chart not found: {file_path}")
    return Response(content=image, media_type="image/png", headers=headers)
