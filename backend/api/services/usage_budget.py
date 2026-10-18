"""LLM spend caps: a per-user monthly budget and a global daily budget.

Every call through ``agents.llm_client`` checks the budget first and records
its estimated cost afterwards. Periods are UTC calendar days/months. Calls made
with a user's *own* OpenAI key are neither limited nor counted, since they don't
spend the shared key's money.

Usage is stored per (user, day) in Postgres when ``DATABASE_URL`` is set, and in
process memory otherwise (which resets on restart). The check happens before a
call, so one in-flight call can overshoot a cap slightly.
"""

from __future__ import annotations

import logging
import threading
from contextlib import contextmanager
from datetime import date, datetime, timezone
from typing import Any, Iterator

from api.services.request_context import get_api_key_override, get_current_user_id

logger = logging.getLogger("api.usage_budget")

# Stored for calls that have no signed-in user, so they still count toward the global cap.
ANONYMOUS_USER = ""


class BudgetExceededError(RuntimeError):
    """Raised before an LLM call when a spend cap has been reached."""

    def __init__(self, scope: str, message: str) -> None:
        super().__init__(message)
        self.scope = scope


class _MemoryStore:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._rows: dict[tuple[str, date], float] = {}

    def add(self, user_id: str, day: date, cost: float, input_tokens: int, output_tokens: int) -> None:
        with self._lock:
            self._rows[(user_id, day)] = self._rows.get((user_id, day), 0.0) + cost

    def user_cost_since(self, user_id: str, since: date) -> float:
        with self._lock:
            return sum(c for (u, d), c in self._rows.items() if u == user_id and d >= since)

    def global_cost_on(self, day: date) -> float:
        with self._lock:
            return sum(c for (_, d), c in self._rows.items() if d == day)


class _PostgresStore:
    def __init__(self, dsn: str, schema: str, table: str) -> None:
        self.dsn = dsn
        self.schema = schema
        self.table = table
        self._initialized = False
        self._init_lock = threading.Lock()

    @contextmanager
    def _connect(self) -> Iterator[Any]:
        from api.services.db_pool import get_pool

        with get_pool(self.dsn).connection() as conn:
            yield conn

    def _ident(self):
        from psycopg import sql

        return sql.SQL("{}.{}").format(sql.Identifier(self.schema), sql.Identifier(self.table))

    def _ensure_schema(self) -> None:
        if self._initialized:
            return
        from psycopg import sql

        with self._init_lock:
            if self._initialized:
                return
            with self._connect() as conn, conn.cursor() as cur:
                cur.execute(sql.SQL("CREATE SCHEMA IF NOT EXISTS {};").format(sql.Identifier(self.schema)))
                cur.execute(
                    sql.SQL(
                        """
                        CREATE TABLE IF NOT EXISTS {} (
                            user_id TEXT NOT NULL,
                            usage_date DATE NOT NULL,
                            cost_usd DOUBLE PRECISION NOT NULL DEFAULT 0,
                            input_tokens BIGINT NOT NULL DEFAULT 0,
                            output_tokens BIGINT NOT NULL DEFAULT 0,
                            PRIMARY KEY (user_id, usage_date)
                        );
                        """
                    ).format(self._ident())
                )
            self._initialized = True

    def add(self, user_id: str, day: date, cost: float, input_tokens: int, output_tokens: int) -> None:
        from psycopg import sql

        self._ensure_schema()
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                sql.SQL(
                    """
                    INSERT INTO {} (user_id, usage_date, cost_usd, input_tokens, output_tokens)
                    VALUES (%s, %s, %s, %s, %s)
                    ON CONFLICT (user_id, usage_date) DO UPDATE SET
                        cost_usd = {t}.cost_usd + EXCLUDED.cost_usd,
                        input_tokens = {t}.input_tokens + EXCLUDED.input_tokens,
                        output_tokens = {t}.output_tokens + EXCLUDED.output_tokens;
                    """
                ).format(self._ident(), t=sql.Identifier(self.table)),
                (user_id, day, cost, input_tokens, output_tokens),
            )

    def user_cost_since(self, user_id: str, since: date) -> float:
        from psycopg import sql

        self._ensure_schema()
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                sql.SQL("SELECT COALESCE(SUM(cost_usd), 0) AS total FROM {} WHERE user_id = %s AND usage_date >= %s;")
                .format(self._ident()),
                (user_id, since),
            )
            return float(cur.fetchone()["total"])

    def global_cost_on(self, day: date) -> float:
        from psycopg import sql

        self._ensure_schema()
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                sql.SQL("SELECT COALESCE(SUM(cost_usd), 0) AS total FROM {} WHERE usage_date = %s;")
                .format(self._ident()),
                (day,),
            )
            return float(cur.fetchone()["total"])


_store: _MemoryStore | _PostgresStore | None = None
_store_lock = threading.Lock()


def _get_store() -> _MemoryStore | _PostgresStore:
    global _store
    with _store_lock:
        if _store is None:
            from api.config import get_settings

            settings = get_settings()
            if settings.database_url:
                _store = _PostgresStore(
                    settings.database_url, settings.postgres_schema, settings.postgres_llm_usage_table
                )
            else:
                _store = _MemoryStore()
        return _store


def _today() -> date:
    return datetime.now(timezone.utc).date()


def estimate_cost(model: str, input_tokens: int, output_tokens: int) -> float:
    """Estimated USD cost of one call from its token counts and the configured prices."""
    from api.config import get_settings

    settings = get_settings()
    if (model or "").startswith("text-embedding"):
        return input_tokens * settings.llm_price_embedding_per_1m / 1_000_000
    return (
        input_tokens * settings.llm_price_input_per_1m
        + output_tokens * settings.llm_price_output_per_1m
    ) / 1_000_000


def check_budget(user_id: str | None = None, using_own_key: bool | None = None) -> None:
    """Raise ``BudgetExceededError`` if the user's monthly or the global daily cap is spent.

    ``user_id`` and ``using_own_key`` default to the current execution context.
    Storage failures are logged and let the call through rather than blocking it.
    """
    if using_own_key is None:
        using_own_key = bool(get_api_key_override("openai"))
    if using_own_key:
        return
    if user_id is None:
        user_id = get_current_user_id()

    from api.config import get_settings

    settings = get_settings()
    user_cap = settings.llm_user_monthly_budget_usd
    global_cap = settings.llm_global_daily_budget_usd
    try:
        store = _get_store()
        today = _today()
        if user_id and user_cap > 0 and store.user_cost_since(user_id, today.replace(day=1)) >= user_cap:
            raise BudgetExceededError(
                "user_monthly",
                f"You've reached your monthly AI usage limit (${user_cap:.2f}). "
                "It resets at the start of next month (UTC), or you can add your own OpenAI API key in Settings.",
            )
        if global_cap > 0 and store.global_cost_on(today) >= global_cap:
            raise BudgetExceededError(
                "global_daily",
                f"The daily AI usage limit for all users (${global_cap:.2f}) has been reached. "
                "Please try again tomorrow (UTC), or add your own OpenAI API key in Settings.",
            )
    except BudgetExceededError:
        raise
    except Exception:  # noqa: BLE001 — a broken usage store must never block analysis
        logger.exception("LLM budget check failed; allowing the call.")


def record_usage(model: str, input_tokens: int, output_tokens: int) -> float:
    """Add one finished call's estimated cost to the current user's (and global) usage."""
    if get_api_key_override("openai"):
        return 0.0
    try:
        input_tokens, output_tokens = int(input_tokens or 0), int(output_tokens or 0)
        cost = estimate_cost(model, input_tokens, output_tokens)
        _get_store().add(get_current_user_id() or ANONYMOUS_USER, _today(), cost, input_tokens, output_tokens)
        return cost
    except Exception:  # noqa: BLE001 — usage tracking must never fail a completed call
        logger.exception("Failed to record LLM usage.")
        return 0.0
