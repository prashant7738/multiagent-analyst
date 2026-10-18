"""Centralized configuration for the API layer.

All tunables are read from environment variables (optionally via a local
``.env`` file) so nothing is hardcoded. Importing this module also guarantees
that:

* the ``backend/`` directory is importable (agents use ``from main import ...``
  and ``from agents.agent_1 import ...``), and
* the process working directory is ``backend/`` so the agents' relative output
  paths (``outputs/charts``, ``outputs/reports``) resolve correctly.
"""

from __future__ import annotations

import os
import sys
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote_plus

from dotenv import load_dotenv

# ---------------------------------------------------------------------------
# Path bootstrapping — run BEFORE the pipeline/agents are imported anywhere.
# ---------------------------------------------------------------------------
# api/ -> backend/
BACKEND_DIR: Path = Path(__file__).resolve().parent.parent

# The existing agents print Unicode (box-drawing) characters. On Windows the
# default console code page is cp1252, which raises UnicodeEncodeError on those
# prints and would abort the pipeline. Force UTF-8 on stdout/stderr so agent
# logging never crashes the background job. This does not modify any agent.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
    except (AttributeError, ValueError):
        pass

# Make ``main`` and ``agents`` importable regardless of how uvicorn is launched.
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

# Agents write charts/reports using paths relative to the current working
# directory. Anchor the process at backend/ so those land in backend/outputs/.
try:
    os.chdir(BACKEND_DIR)
except OSError:
    pass

# Load environment variables from backend/.env (OPENAI_API_KEY…).
load_dotenv(BACKEND_DIR / ".env")
load_dotenv()  # also honor a repo-root .env if present


_DEV_CORS_ORIGINS = (
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:4173",
    "http://127.0.0.1:4173",
    "http://localhost:3000",
)


def _get_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _get_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        return default


def _get_float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        return default


def _build_database_url() -> str | None:
    raw = os.getenv("DATABASE_URL")
    if raw:
        return raw

    host = os.getenv("POSTGRES_HOST")
    port = os.getenv("POSTGRES_PORT", "5432")
    database = os.getenv("POSTGRES_DB")
    user = os.getenv("POSTGRES_USER")
    password = os.getenv("POSTGRES_PASSWORD")
    if not all([host, database, user, password]):
        return None

    return (
        f"postgresql://{quote_plus(user)}:{quote_plus(password)}"
        f"@{host}:{port}/{database}"
    )


class Settings:
    """Immutable-ish view over environment-driven settings."""

    def __init__(self) -> None:
        self.app_name: str = os.getenv("API_APP_NAME", "MultiAgent DataAnalyst API")
        self.version: str = os.getenv("API_VERSION", "1.0.0")

        # "production" turns on fail-fast checks for settings that are only
        # tolerable on a developer machine (CORS wildcard, on-disk encryption key).
        self.environment: str = os.getenv("APP_ENV", "development").strip().lower()
        self.is_production: bool = self.environment in {"production", "prod"}

        self.host: str = os.getenv("API_HOST", "0.0.0.0")
        self.port: int = _get_int("API_PORT", 8000)
        self.reload: bool = _get_bool("API_RELOAD", False)
        self.log_level: str = os.getenv("API_LOG_LEVEL", "info")

        # Optional PostgreSQL persistence for job history / results.
        self.database_url: str | None = _build_database_url()
        self.postgres_schema: str = os.getenv("POSTGRES_SCHEMA", "public")
        self.postgres_jobs_table: str = os.getenv("POSTGRES_JOBS_TABLE", "analysis_jobs")
        self.postgres_users_table: str = os.getenv("POSTGRES_USERS_TABLE", "app_users")
        self.postgres_sessions_table: str = os.getenv("POSTGRES_SESSIONS_TABLE", "app_sessions")
        self.postgres_user_settings_table: str = os.getenv("POSTGRES_USER_SETTINGS_TABLE", "user_api_keys")

        # RAG dataset-chat: pgvector-backed row + fact embeddings (requires database_url).
        # Embeddings are computed via the OpenAI embeddings API (OPENAI_API_KEY required).
        self.rag_embeddings_table: str = os.getenv("RAG_EMBEDDINGS_TABLE", "dataset_embeddings")
        self.rag_embedding_model: str = os.getenv("RAG_EMBEDDING_MODEL", "text-embedding-3-small")
        self.rag_embedding_dim: int = _get_int("RAG_EMBEDDING_DIM", 1536)
        self.openai_api_key: str | None = os.getenv("OPENAI_API_KEY") or None
        self.openai_model: str = os.getenv("OPENAI_MODEL", "gpt-6-luna")
        self.rag_max_rows: int = _get_int("RAG_MAX_ROWS", 20000)
        self.rag_embed_batch_size: int = _get_int("RAG_EMBED_BATCH_SIZE", 100)
        self.rag_top_k_rows: int = _get_int("RAG_TOP_K_ROWS", 8)
        self.rag_top_k_facts: int = _get_int("RAG_TOP_K_FACTS", 6)
        # Rows per pandas chunk while reading + reservoir-sampling the upload for
        # row embedding — caps peak memory regardless of total file size.
        self.rag_read_chunk_rows: int = _get_int("RAG_READ_CHUNK_ROWS", 25000)
        # A RAG build stuck in "building" with no progress for this long is
        # treated as dead (e.g. the host spun the process down mid-build) and
        # reset so the next chat turn can retry it.
        self.rag_build_timeout_seconds: int = _get_int("RAG_BUILD_TIMEOUT_SECONDS", 900)

        # LLM spend caps (USD, UTC calendar periods) applied to calls made with the
        # shared OPENAI_API_KEY. 0 or negative disables a cap.
        self.llm_user_monthly_budget_usd: float = _get_float("LLM_USER_MONTHLY_BUDGET_USD", 1.0)
        self.llm_global_daily_budget_usd: float = _get_float("LLM_GLOBAL_DAILY_BUDGET_USD", 1.0)
        self.postgres_llm_usage_table: str = os.getenv("POSTGRES_LLM_USAGE_TABLE", "llm_usage")
        # USD per 1M tokens, used to turn API token counts into a cost estimate.
        # Override these to match the model set in OPENAI_MODEL.
        self.llm_price_input_per_1m: float = _get_float("LLM_PRICE_INPUT_PER_1M", 1.0)
        self.llm_price_output_per_1m: float = _get_float("LLM_PRICE_OUTPUT_PER_1M", 4.0)
        self.llm_price_embedding_per_1m: float = _get_float("LLM_PRICE_EMBEDDING_PER_1M", 0.02)

        # Filesystem layout (all absolute, derived from backend/).
        self.backend_dir: Path = BACKEND_DIR
        self.outputs_dir: Path = BACKEND_DIR / os.getenv("API_OUTPUTS_DIR", "outputs")
        self.charts_dir: Path = self.outputs_dir / "charts"
        self.reports_dir: Path = self.outputs_dir / "reports"
        self.uploads_dir: Path = BACKEND_DIR / os.getenv("API_UPLOADS_DIR", "uploads")

        # Upload constraints.
        self.max_upload_bytes: int = _get_int("API_MAX_UPLOAD_MB", 50) * 1024 * 1024
        self.allowed_extensions: set[str] = {".csv"}

        # SSE tuning.
        self.sse_poll_interval: float = float(os.getenv("API_SSE_POLL_INTERVAL", "0.15"))
        self.sse_keepalive_interval: float = float(os.getenv("API_SSE_KEEPALIVE", "15"))

        # Login sessions: an idle timeout that slides on use, capped by an absolute lifetime.
        self.session_idle_ttl_seconds: int = _get_int("AUTH_SESSION_IDLE_DAYS", 7) * 86400
        self.session_max_ttl_seconds: int = _get_int("AUTH_SESSION_MAX_DAYS", 30) * 86400
        # Credential-endpoint rate limits (per client IP and per account).
        self.login_max_failures: int = _get_int("AUTH_LOGIN_MAX_FAILURES", 5)
        self.login_window_seconds: int = _get_int("AUTH_LOGIN_WINDOW_SECONDS", 15 * 60)
        self.signup_max_per_window: int = _get_int("AUTH_SIGNUP_MAX_PER_HOUR", 10)
        self.signup_window_seconds: int = 60 * 60
        # Honor X-Forwarded-For for the client IP — enable only behind a trusted proxy (Render, nginx).
        self.trust_proxy_headers: bool = _get_bool("API_TRUST_PROXY", False)

        # Job retention / concurrency.
        self.max_concurrent_jobs: int = _get_int("API_MAX_CONCURRENT_JOBS", 4)
        # Finished jobs stay in memory this long (they remain in the store and reload on demand).
        self.job_ttl_seconds: int = _get_int("API_JOB_TTL_SECONDS", 60 * 60)
        # Analyses a single user may have queued or running at once, and how many may wait in
        # the queue behind the running ones before new uploads are turned away.
        self.max_active_jobs_per_user: int = _get_int("API_MAX_ACTIVE_JOBS_PER_USER", 2)
        self.max_queued_jobs: int = _get_int("API_MAX_QUEUED_JOBS", 20)
        # Delete finished analyses (record, upload, charts, embeddings) older than this many days. 0 = keep.
        self.retention_days: int = _get_int("API_RETENTION_DAYS", 0)
        self.janitor_interval_seconds: int = _get_int("API_JANITOR_INTERVAL_SECONDS", 600)

        # CORS — comma-separated origins. Development defaults to the local Vite ports;
        # production must name its frontend origin(s) explicitly (no wildcard).
        origins = os.getenv("API_CORS_ORIGINS") or ",".join(_DEV_CORS_ORIGINS)
        self.cors_origins: list[str] = [o.strip().rstrip("/") for o in origins.split(",") if o.strip()]
        if self.is_production and (not os.getenv("API_CORS_ORIGINS") or "*" in self.cors_origins):
            raise RuntimeError(
                "API_CORS_ORIGINS must list the frontend origin(s) explicitly when APP_ENV=production "
                "(a wildcard is not allowed)."
            )

        self._ensure_dirs()

    def _ensure_dirs(self) -> None:
        for directory in (self.outputs_dir, self.charts_dir, self.reports_dir, self.uploads_dir):
            directory.mkdir(parents=True, exist_ok=True)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return a cached singleton of the application settings."""
    return Settings()
