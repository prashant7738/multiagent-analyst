"""Optional PostgreSQL persistence for application users and their login sessions."""

from __future__ import annotations

import hashlib
import secrets
import threading
import time
from contextlib import contextmanager
from functools import lru_cache
from typing import Any, Iterator
from uuid import uuid4

import psycopg
from psycopg import errors, sql

from api.services.db_pool import get_pool
from api.services.passwords import hash_password, verify_password

_DAY_SECONDS = 86400
# A session's last_used_at / sliding expiry is only written back this often.
_TOUCH_INTERVAL_SECONDS = 600
# Resolved tokens are cached briefly so a burst of requests costs one DB lookup.
_TOKEN_CACHE_SECONDS = 30.0


def hash_token(token: str) -> str:
    """Session tokens are 256-bit random values, so a fast hash is sufficient at rest."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class PostgresAuthStore:
    def __init__(
        self,
        dsn: str,
        schema: str = "public",
        table: str = "app_users",
        sessions_table: str = "app_sessions",
        idle_ttl_seconds: int = 7 * _DAY_SECONDS,
        max_ttl_seconds: int = 30 * _DAY_SECONDS,
    ) -> None:
        self.dsn = dsn
        self.schema = schema
        self.table = table
        self.sessions_table = sessions_table
        self.idle_ttl_seconds = idle_ttl_seconds
        self.max_ttl_seconds = max_ttl_seconds
        self._initialized = False
        self._init_lock = threading.Lock()
        self._token_cache: dict[str, tuple[float, dict[str, Any]]] = {}
        self._cache_lock = threading.Lock()

    @contextmanager
    def _connect(self) -> Iterator[psycopg.Connection]:
        with get_pool(self.dsn).connection() as conn:
            yield conn

    def ensure_schema(self) -> None:
        """Create/migrate tables once per process (also called eagerly at app startup)."""
        self._ensure_schema()

    def _ensure_schema(self) -> None:
        if self._initialized:
            return
        with self._init_lock:
            if self._initialized:
                return
            self._create_schema()

    def _create_schema(self) -> None:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(sql.SQL("CREATE SCHEMA IF NOT EXISTS {};").format(sql.Identifier(self.schema)))
                cur.execute(
                    sql.SQL(
                        """
                        CREATE TABLE IF NOT EXISTS {}.{} (
                            user_id TEXT PRIMARY KEY,
                            name TEXT NOT NULL,
                            email TEXT NOT NULL,
                            email_lower TEXT NOT NULL UNIQUE,
                            password_hash TEXT NOT NULL,
                            created_at TIMESTAMPTZ NOT NULL,
                            updated_at TIMESTAMPTZ NOT NULL
                        );
                        """
                    ).format(sql.Identifier(self.schema), sql.Identifier(self.table))
                )
                # Earlier versions stored the raw bearer token as the primary key. Sessions are
                # disposable, so drop that table (everyone signs in again) rather than keep
                # plaintext credentials around.
                cur.execute(
                    """
                    SELECT 1 FROM information_schema.columns
                    WHERE table_schema = %s AND table_name = %s AND column_name = 'token'
                    """,
                    (self.schema, self.sessions_table),
                )
                if cur.fetchone():
                    cur.execute(
                        sql.SQL("DROP TABLE {}.{};").format(
                            sql.Identifier(self.schema), sql.Identifier(self.sessions_table)
                        )
                    )
                cur.execute(
                    sql.SQL(
                        """
                        CREATE TABLE IF NOT EXISTS {}.{} (
                            token_hash TEXT PRIMARY KEY,
                            user_id TEXT NOT NULL,
                            created_at TIMESTAMPTZ NOT NULL,
                            last_used_at TIMESTAMPTZ NOT NULL,
                            expires_at TIMESTAMPTZ NOT NULL
                        );
                        """
                    ).format(sql.Identifier(self.schema), sql.Identifier(self.sessions_table))
                )
                cur.execute(
                    sql.SQL("CREATE INDEX IF NOT EXISTS {} ON {}.{} (user_id);").format(
                        sql.Identifier(f"idx_{self.sessions_table}_user_id"),
                        sql.Identifier(self.schema),
                        sql.Identifier(self.sessions_table),
                    )
                )
                cur.execute(
                    sql.SQL("CREATE INDEX IF NOT EXISTS {} ON {}.{} (expires_at);").format(
                        sql.Identifier(f"idx_{self.sessions_table}_expires_at"),
                        sql.Identifier(self.schema),
                        sql.Identifier(self.sessions_table),
                    )
                )
        self._initialized = True

    @staticmethod
    def _normalize_email(email: str) -> str:
        return email.strip().lower()

    @staticmethod
    def _public_user(row: dict[str, Any]) -> dict[str, Any]:
        return {
            "user_id": row["user_id"],
            "name": row["name"],
            "email": row["email"],
            "created_at": row["created_at"],
        }

    def get_user_by_email(self, email: str) -> dict[str, Any] | None:
        self._ensure_schema()
        normalized = self._normalize_email(email)
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    sql.SQL("SELECT * FROM {}.{} WHERE email_lower = %s;").format(
                        sql.Identifier(self.schema), sql.Identifier(self.table)
                    ),
                    (normalized,),
                )
                row = cur.fetchone()
        return dict(row) if row else None

    def create_user(self, name: str, email: str, password: str) -> dict[str, Any]:
        self._ensure_schema()
        normalized_email = self._normalize_email(email)
        existing = self.get_user_by_email(normalized_email)
        if existing is not None:
            raise ValueError("An account with that email already exists.")

        record = {
            "user_id": uuid4().hex,
            "name": name.strip(),
            "email": email.strip(),
            "email_lower": normalized_email,
            "password_hash": hash_password(password),
        }

        with self._connect() as conn:
            with conn.cursor() as cur:
                try:
                    cur.execute(
                        sql.SQL(
                            """
                            INSERT INTO {}.{}
                            (user_id, name, email, email_lower, password_hash, created_at, updated_at)
                            VALUES (%(user_id)s, %(name)s, %(email)s, %(email_lower)s, %(password_hash)s, NOW(), NOW());
                            """
                        ).format(sql.Identifier(self.schema), sql.Identifier(self.table)),
                        record,
                    )
                except errors.UniqueViolation as exc:
                    raise ValueError("An account with that email already exists.") from exc

        saved = self.get_user_by_email(normalized_email)
        if saved is None:
            raise RuntimeError("Failed to create user.")
        return self._public_user(saved)

    def authenticate_user(self, email: str, password: str) -> dict[str, Any] | None:
        user = self.get_user_by_email(email)
        valid, needs_rehash = verify_password(password, user["password_hash"] if user else None)
        if user is None or not valid:
            return None
        if needs_rehash:
            self._update_password_hash(user["user_id"], hash_password(password))
        return self._public_user(user)

    def _update_password_hash(self, user_id: str, password_hash: str) -> None:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    sql.SQL("UPDATE {}.{} SET password_hash = %s, updated_at = NOW() WHERE user_id = %s;").format(
                        sql.Identifier(self.schema), sql.Identifier(self.table)
                    ),
                    (password_hash, user_id),
                )

    def create_session(self, user_id: str) -> str:
        """Issue a new opaque bearer token for ``user_id``. Only its hash is persisted."""
        self._ensure_schema()
        token = secrets.token_urlsafe(32)
        lifetime = min(self.idle_ttl_seconds, self.max_ttl_seconds)
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    sql.SQL(
                        """
                        INSERT INTO {}.{} (token_hash, user_id, created_at, last_used_at, expires_at)
                        VALUES (%s, %s, NOW(), NOW(), NOW() + make_interval(secs => %s));
                        """
                    ).format(sql.Identifier(self.schema), sql.Identifier(self.sessions_table)),
                    (hash_token(token), user_id, lifetime),
                )
        return token

    def _cache_get(self, token_hash: str) -> dict[str, Any] | None:
        with self._cache_lock:
            entry = self._token_cache.get(token_hash)
            if entry is None:
                return None
            if entry[0] < time.monotonic():
                self._token_cache.pop(token_hash, None)
                return None
            return dict(entry[1])

    def _cache_put(self, token_hash: str, user: dict[str, Any]) -> None:
        with self._cache_lock:
            if len(self._token_cache) > 2048:
                self._token_cache.clear()
            self._token_cache[token_hash] = (time.monotonic() + _TOKEN_CACHE_SECONDS, dict(user))

    def get_user_by_token(self, token: str) -> dict[str, Any] | None:
        """Resolve a bearer token to its user if the session exists and hasn't expired.

        Valid sessions slide forward (idle timeout), never past the absolute lifetime.
        """
        token_hash = hash_token(token)
        cached = self._cache_get(token_hash)
        if cached is not None:
            return cached

        self._ensure_schema()
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    sql.SQL(
                        """
                        SELECT u.*, (s.last_used_at < NOW() - make_interval(secs => %s)) AS stale
                        FROM {schema}.{sessions} s
                        JOIN {schema}.{users} u ON u.user_id = s.user_id
                        WHERE s.token_hash = %s AND s.expires_at > NOW();
                        """
                    ).format(
                        schema=sql.Identifier(self.schema),
                        users=sql.Identifier(self.table),
                        sessions=sql.Identifier(self.sessions_table),
                    ),
                    (_TOUCH_INTERVAL_SECONDS, token_hash),
                )
                row = cur.fetchone()
                if row is None:
                    return None
                if row["stale"]:
                    cur.execute(
                        sql.SQL(
                            """
                            UPDATE {}.{}
                            SET last_used_at = NOW(),
                                expires_at = LEAST(NOW() + make_interval(secs => %s),
                                                   created_at + make_interval(secs => %s))
                            WHERE token_hash = %s;
                            """
                        ).format(sql.Identifier(self.schema), sql.Identifier(self.sessions_table)),
                        (self.idle_ttl_seconds, self.max_ttl_seconds, token_hash),
                    )
        user = self._public_user(row)
        self._cache_put(token_hash, user)
        return user

    def delete_session(self, token: str) -> None:
        """Invalidate a bearer token (logout). No-op if it doesn't exist."""
        self._ensure_schema()
        token_hash = hash_token(token)
        with self._cache_lock:
            self._token_cache.pop(token_hash, None)
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    sql.SQL("DELETE FROM {}.{} WHERE token_hash = %s;").format(
                        sql.Identifier(self.schema), sql.Identifier(self.sessions_table)
                    ),
                    (token_hash,),
                )

    def purge_expired_sessions(self) -> int:
        """Delete expired sessions. Returns how many were removed."""
        self._ensure_schema()
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    sql.SQL("DELETE FROM {}.{} WHERE expires_at <= NOW();").format(
                        sql.Identifier(self.schema), sql.Identifier(self.sessions_table)
                    )
                )
                return cur.rowcount


@lru_cache(maxsize=8)
def _cached_store(
    dsn: str, schema: str, table: str, sessions_table: str, idle_ttl_seconds: int, max_ttl_seconds: int
) -> PostgresAuthStore:
    return PostgresAuthStore(
        dsn,
        schema=schema,
        table=table,
        sessions_table=sessions_table,
        idle_ttl_seconds=idle_ttl_seconds,
        max_ttl_seconds=max_ttl_seconds,
    )


def get_shared_auth_store(settings: Any) -> PostgresAuthStore:
    """Process-wide store for the configured database (schema checks run once, tokens cache is shared)."""
    return _cached_store(
        settings.database_url,
        settings.postgres_schema,
        settings.postgres_users_table,
        settings.postgres_sessions_table,
        settings.session_idle_ttl_seconds,
        settings.session_max_ttl_seconds,
    )
