"""FastAPI application factory.

Wires configuration, CORS, logging, global exception handling, and all routers
into a single ASGI app. Importing this module (via ``api.config``) also
bootstraps ``sys.path`` and the working directory so the existing pipeline and
agents import unchanged.
"""

from __future__ import annotations

import logging

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

# NOTE: importing api.config first performs the sys.path / cwd bootstrap.
from api.config import Settings, get_settings
from api.middleware.cors import configure_cors
from api.middleware.security_headers import SecurityHeadersMiddleware
from api.utils.errors import new_error_id
from api.utils.serialization import json_safe
from api.routes import analysis, auth, chat, health, jobs, reports, settings as settings_routes

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
# matplotlib.category logs an INFO line every time a chart is given category
# labels that happen to be numeric-looking strings (year/month/code columns).
# Categorical treatment is intentional for our distribution/ranking bars, so
# this is pure noise — drop it below INFO.
logging.getLogger("matplotlib.category").setLevel(logging.WARNING)
logger = logging.getLogger("api.app")


def create_app() -> FastAPI:
    """Build and configure the FastAPI application."""
    settings: Settings = get_settings()

    app = FastAPI(
        title=settings.app_name,
        version=settings.version,
        description=(
            "HTTP + SSE communication layer around the MultiAgent DataAnalyst "
            "LangGraph pipeline (Agents 1-6)."
        ),
    )

    # Added before CORS so CORS ends up outermost and also covers preflight/error responses.
    app.add_middleware(SecurityHeadersMiddleware, hsts=settings.is_production)
    configure_cors(app)

    # ── Routers ───────────────────────────────────────────────────────────
    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(analysis.router)
    app.include_router(reports.router)
    app.include_router(jobs.router)
    app.include_router(chat.router)
    app.include_router(settings_routes.router)

    # ── Global exception handlers — never crash, always JSON ─────────────
    @app.exception_handler(RequestValidationError)
    async def _on_validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        # Drop the offending input/ctx: they can hold secrets (e.g. a rejected password)
        # that must not be logged or echoed back.
        errors = [{k: v for k, v in err.items() if k not in {"input", "ctx", "url"}} for err in exc.errors()]
        logger.warning("Validation error on %s: %s", request.url.path, errors)
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            content={"status": "error", "message": "Request validation failed",
                     "detail": json_safe(errors)},
        )

    @app.exception_handler(Exception)
    async def _on_unhandled(request: Request, exc: Exception) -> JSONResponse:
        error_id = new_error_id()
        logger.exception("Unhandled error on %s [ref %s]", request.url.path, error_id)
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={"status": "error", "message": "Internal server error",
                     "detail": f"Unexpected error (reference {error_id})."},
        )

    @app.get("/", tags=["meta"])
    async def root() -> dict[str, str]:
        return {
            "name": settings.app_name,
            "version": settings.version,
            "docs": "/docs",
            "health": "/api/health",
        }

    @app.on_event("startup")
    async def _prepare_services() -> None:
        """Validate security-critical config and prepare auth storage once at boot."""
        from fastapi.concurrency import run_in_threadpool

        from api.services import crypto

        if settings.is_production:
            # Raises MissingEncryptionKeyError -> the process refuses to start.
            crypto.validate_configuration()

        if not settings.database_url:
            return

        def _prepare_auth_store() -> None:
            from api.services.auth_store import get_shared_auth_store

            store = get_shared_auth_store(settings)
            store.ensure_schema()
            removed = store.purge_expired_sessions()
            if removed:
                logger.info("Purged %d expired login session(s).", removed)

        try:
            await run_in_threadpool(_prepare_auth_store)
        except Exception:  # noqa: BLE001 — schema setup is retried lazily on first use
            logger.warning("Auth storage preparation skipped at startup.", exc_info=True)

    @app.on_event("startup")
    async def _start_janitor() -> None:
        """Fail jobs orphaned by a restart, then keep memory/disk/session housekeeping running."""
        from fastapi.concurrency import run_in_threadpool

        from api.services.job_manager import get_job_manager
        from api.services.janitor import Janitor, run_once

        try:
            manager = get_job_manager()
            auth_store = None
            if settings.database_url:
                from api.services.auth_store import get_shared_auth_store

                auth_store = get_shared_auth_store(settings)
            report = await run_in_threadpool(run_once, manager, settings, auth_store)
            if any(report.values()):
                logger.info("Startup housekeeping: %s", report)
            janitor = Janitor(manager, settings, auth_store, settings.janitor_interval_seconds)
            janitor.start()
            app.state.janitor = janitor
        except Exception:  # noqa: BLE001 — housekeeping must never stop the API from booting
            logger.warning("Janitor not started.", exc_info=True)

    @app.on_event("shutdown")
    async def _stop_janitor() -> None:
        janitor = getattr(app.state, "janitor", None)
        if janitor is not None:
            janitor.stop()

    @app.on_event("startup")
    async def _sweep_stale_rag_builds() -> None:
        """Mark RAG builds orphaned by a previous server restart as failed.

        A ``building`` job whose build thread died with the old process would
        otherwise block rebuilds forever (try_begin_rag_build refuses while
        building) and leave the frontend indicator spinning indefinitely.
        """
        from api.services.job_manager import get_job_manager

        try:
            manager = get_job_manager()
        except Exception:  # noqa: BLE001 — persistence may be unavailable at boot
            logger.warning("RAG startup sweep skipped: job manager unavailable.")
            return
        migrated = False
        if settings.database_url:
            try:
                from api.services import rag_service

                # Recreates the embeddings table when the embedding width changed
                # (e.g. 768-dim Hugging Face -> 1536-dim OpenAI); old indexes are invalid.
                migrated = rag_service.migrate_if_needed()
            except Exception:  # noqa: BLE001 — the schema is retried lazily on first RAG use
                logger.warning("RAG schema migration check skipped.", exc_info=True)
        for job in manager.list_jobs():
            if migrated and job.rag_status in {"ready", "building", "failed"}:
                manager.set_rag_status(job.job_id, "not_built")
                continue
            if job.rag_status == "building":
                manager.set_rag_status(job.job_id, "failed", error="Indexing was interrupted by a server restart.")
                logger.warning("Marked stale RAG build for job %s as failed.", job.job_id)

    logger.info("%s v%s initialized.", settings.app_name, settings.version)
    return app


app = create_app()
