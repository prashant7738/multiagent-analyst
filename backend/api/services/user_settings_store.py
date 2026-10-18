"""Per-user OpenAI API key storage, encrypted at rest.

Lets a signed-in user supply their own key when the app's shared/default key
is out of quota, revoked, or otherwise not working — used to override the
process-wide key in ``api/config.py`` for that user's own jobs/chat/RAG only.
"""

from __future__ import annotations

from contextlib import contextmanager
from functools import lru_cache
from typing import Any, Iterator

import psycopg
from psycopg import sql

from api.services.crypto import decrypt, encrypt
from api.services.db_pool import get_pool

_FIELDS = ("openai_api_key",)


class PostgresUserSettingsStore:
    def __init__(self, dsn: str, schema: str = "public", table: str = "user_api_keys") -> None:
        self.dsn = dsn
        self.schema = schema
        self.table = table
        self._initialized = False

    @contextmanager
    def _connect(self) -> Iterator[psycopg.Connection]:
        with get_pool(self.dsn).connection() as conn:
            yield conn

    def _ensure_schema(self) -> None:
        if self._initialized:
            return
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(sql.SQL("CREATE SCHEMA IF NOT EXISTS {};").format(sql.Identifier(self.schema)))
                cur.execute(
                    sql.SQL(
                        """
                        CREATE TABLE IF NOT EXISTS {}.{} (
                            user_id TEXT PRIMARY KEY,
                            openai_api_key TEXT,
                            updated_at TIMESTAMPTZ NOT NULL
                        );
                        """
                    ).format(sql.Identifier(self.schema), sql.Identifier(self.table))
                )
                # Tables created before the OpenAI migration lack this column (their
                # legacy groq/gemini/hf columns are simply left unused).
                cur.execute(
                    sql.SQL("ALTER TABLE {}.{} ADD COLUMN IF NOT EXISTS openai_api_key TEXT;").format(
                        sql.Identifier(self.schema), sql.Identifier(self.table)
                    )
                )
        self._initialized = True

    def get_keys(self, user_id: str) -> dict[str, str | None]:
        """Return this user's decrypted keys, e.g. {"openai_api_key": "sk-...", ...}.

        A field is None if never set. Internal use only (pipeline/chat/RAG) —
        never return this dict's values directly to the frontend.
        """
        self._ensure_schema()
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    sql.SQL("SELECT * FROM {}.{} WHERE user_id = %s;").format(
                        sql.Identifier(self.schema), sql.Identifier(self.table)
                    ),
                    (user_id,),
                )
                row = cur.fetchone()
        if row is None:
            return {field: None for field in _FIELDS}
        return {
            field: (decrypt(row[field]) if row.get(field) else None)
            for field in _FIELDS
        }

    def save_keys(self, user_id: str, updates: dict[str, str | None]) -> None:
        """Upsert ``updates`` onto this user's stored keys.

        Only keys present in ``updates`` are touched. A value of "" clears that
        field; any other non-empty string replaces it (encrypted); a key absent
        from ``updates`` is left as-is.
        """
        self._ensure_schema()
        current = self.get_keys(user_id)
        merged: dict[str, str | None] = dict(current)
        for field, value in updates.items():
            if field not in _FIELDS:
                continue
            if value == "":
                merged[field] = None
            elif value is not None:
                merged[field] = value

        payload = {
            "user_id": user_id,
            **{field: (encrypt(merged[field]) if merged.get(field) else None) for field in _FIELDS},
        }

        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    sql.SQL(
                        """
                        INSERT INTO {}.{} (user_id, openai_api_key, updated_at)
                        VALUES (%(user_id)s, %(openai_api_key)s, NOW())
                        ON CONFLICT (user_id) DO UPDATE SET
                            openai_api_key = EXCLUDED.openai_api_key,
                            updated_at = NOW();
                        """
                    ).format(sql.Identifier(self.schema), sql.Identifier(self.table)),
                    payload,
                )


@lru_cache(maxsize=8)
def get_shared_user_settings_store(dsn: str, schema: str, table: str) -> PostgresUserSettingsStore:
    """Process-wide store so the schema check runs once, not on every request."""
    return PostgresUserSettingsStore(dsn, schema=schema, table=table)
