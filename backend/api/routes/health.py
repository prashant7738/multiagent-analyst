"""Health check route."""

from __future__ import annotations

import os
import time
import logging
from fastapi import APIRouter, Depends

from api.config import Settings, get_settings
from api.models.schemas import AuthUser, HealthResponse, LLMHealthStatus, RAGHealthStatus
from api.routes.auth import get_optional_user

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api", tags=["health"])

# The passive /api/health poll (frontend hits this every 30s) makes a real
# completion call instead of a free listing call, to catch wrong model IDs
# and exhausted quota (see the check function below). Cache the result for a
# short TTL so passive polling stays cheap; the manual
# "Test Connections" button (/health/test-llm) always bypasses this cache.
_HEALTH_CACHE_TTL_SECONDS = 90
_health_cache: dict[str, tuple[float, str]] = {}


def _cached_check(key: str, check_fn) -> str:
    now = time.monotonic()
    cached = _health_cache.get(key)
    if cached is not None and (now - cached[0]) < _HEALTH_CACHE_TTL_SECONDS:
        return cached[1]
    value = check_fn()
    _health_cache[key] = (now, value)
    return value


def _check_openai_health(api_key: str | None = None) -> str:
    """Check OpenAI with the exact production model + call shape, not just connectivity.

    A bare ``models.list()`` only proves the key is valid; this sends a minimal real
    completion with the configured ``OPENAI_MODEL`` so a wrong/retired model ID or an
    exhausted quota shows up here instead of silently degrading every agent to its
    deterministic fallback.

    ``api_key``, when passed, is tested in place of the configured ``OPENAI_API_KEY``
    env var — used by the "test my key" flow before a user-submitted key is saved.
    """
    try:
        api_key = api_key or os.getenv("OPENAI_API_KEY")
        if not api_key:
            logger.debug("OpenAI: API key not configured")
            return "not_configured"

        from agents import llm_client

        client = llm_client._make_client(api_key)
        llm_client._create_completion(
            client, system_prompt="Reply with a JSON object.", user_content='Reply with {"ok": true}',
            max_tokens=64, temperature=0, json_mode=True,
        )
        logger.debug("OpenAI: Health check passed")
        return "healthy"
    except Exception as e:
        error_msg = str(e).lower()
        logger.info(f"OpenAI health check failed: {type(e).__name__}: {e}")
        if "insufficient_quota" in error_msg or "quota" in error_msg or "429" in error_msg or "rate limit" in error_msg:
            return "quota_exceeded"
        if "model_not_found" in error_msg or "does not exist" in error_msg or "404" in error_msg:
            return "model_unavailable"
        if "401" in error_msg or "incorrect api key" in error_msg or "invalid_api_key" in error_msg:
            return "invalid_key"
        if "403" in error_msg or "permission" in error_msg:
            return "unauthorized"
        return "unreachable"


def _check_database_health() -> str:
    """Check if the Postgres database backing RAG dataset-chat is reachable and has pgvector.

    This is intentionally separate from the LLM check above: OpenAI can be
    "healthy" while RAG chat is dead in the water because DATABASE_URL isn't set, the
    database is unreachable, or the ``vector`` extension was never installed.
    """
    settings = get_settings()
    dsn = settings.database_url
    if not dsn:
        logger.debug("Database: DATABASE_URL not configured")
        return "not_configured"

    try:
        import psycopg

        with psycopg.connect(dsn, connect_timeout=5) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1 FROM pg_extension WHERE extname = 'vector';")
                if cur.fetchone() is None:
                    logger.debug("Database: vector extension not installed")
                    return "extension_missing"
        logger.debug("Database: Health check passed")
        return "healthy"
    except Exception as e:
        error_msg = str(e).lower()
        logger.info(f"Database health check failed: {type(e).__name__}: {e}")
        if "password" in error_msg or "authentication" in error_msg:
            return "auth_failed"
        return "unreachable"


@router.get("/health", response_model=HealthResponse)
@router.head("/health", response_model=HealthResponse)
async def health(settings: Settings = Depends(get_settings)) -> HealthResponse:
    """Liveness probe for the API layer plus LLM connectivity and RAG infra checks.

    Provider checks are cached for _HEALTH_CACHE_TTL_SECONDS — this endpoint is polled
    every 30s by the frontend, and each check is now a real, quota-metered API call.

    Also registered for HEAD (not just GET): uptime monitors (UptimeRobot, etc.) default
    to HEAD requests, which FastAPI does not auto-derive from a GET-only route — without
    this, every such monitor gets a 405 and never actually keeps the service warm.
    """
    openai_status = _cached_check("openai", _check_openai_health)
    db_status = _cached_check("database", _check_database_health)
    logger.info(f"Health check: OpenAI={openai_status}, Database={db_status}")
    return HealthResponse(
        status="healthy",
        version=settings.version,
        llm=LLMHealthStatus(openai=openai_status),
        rag=RAGHealthStatus(database=db_status),
    )


def _saved_user_keys(settings: Settings, user: AuthUser | None) -> dict[str, str]:
    """The signed-in user's saved provider keys, or {} for anon / no DB / error.

    Keyed by the settings store's field names (currently just ``openai_api_key``).
    """
    if user is None or not settings.database_url:
        return {}
    try:
        from api.routes.settings import get_user_settings_store  # deferred: avoids import cycle

        return {k: v for k, v in (get_user_settings_store(settings).get_keys(user.user_id) or {}).items() if v}
    except Exception:  # noqa: BLE001 — fall back to shared/default keys
        logger.info("test-llm: could not load saved keys for %s; testing shared defaults.", user.user_id)
        return {}


@router.post("/health/test-llm", response_model=HealthResponse)
async def test_llm(
    settings: Settings = Depends(get_settings),
    user: AuthUser | None = Depends(get_optional_user),
) -> HealthResponse:
    """On-demand test of LLM connectivity and RAG infra (the "Test Connections" button).

    Tests the *effective* key per provider: the signed-in caller's saved key when
    they have one, otherwise the shared/default key — so this reflects exactly what
    a real analysis or chat request for that user would use.

    Always bypasses the passive-poll cache. The results are written back into that
    cache only when they reflect the shared defaults (no per-user key was used) —
    otherwise one user's key status would bleed into the public /api/health poll.
    """
    logger.info("Running on-demand health tests (user=%s)...", getattr(user, "user_id", None))
    now = time.monotonic()
    saved = _saved_user_keys(settings, user)

    openai_status = _check_openai_health(saved.get("openai_api_key"))
    db_status = _check_database_health()

    if not saved:  # only cache when we tested the shared defaults
        _health_cache["openai"] = (now, openai_status)
    _health_cache["database"] = (now, db_status)

    logger.info(f"Health test results: OpenAI={openai_status}, Database={db_status}")
    return HealthResponse(
        status="healthy",
        version=settings.version,
        llm=LLMHealthStatus(openai=openai_status),
        rag=RAGHealthStatus(database=db_status),
    )
