"""Symmetric encryption for secrets stored at rest (user-submitted LLM API keys).

Key material comes from ``APP_ENCRYPTION_KEY``. The value may be a Fernet key
(urlsafe-base64, 32 bytes) or any other secret string — the latter is stretched
into a Fernet key with SHA-256, so platform-generated random secrets work too.

When it is unset, development mode generates a key once and caches it in
``backend/.encryption_key`` (gitignored). Production refuses to start without
an explicit key, because a per-instance key file is lost on redeploy (making
every saved API key undecryptable) and can't be shared across instances.
"""

from __future__ import annotations

import base64
import hashlib
import os
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

_BACKEND_DIR = Path(__file__).resolve().parent.parent.parent
_KEY_FILE = _BACKEND_DIR / ".encryption_key"

_fernet: Fernet | None = None


class MissingEncryptionKeyError(RuntimeError):
    pass


def _is_production() -> bool:
    return os.getenv("APP_ENV", "development").strip().lower() in {"production", "prod"}


def _normalize_key(raw: str) -> bytes:
    key = raw.strip().encode("utf-8")
    try:
        Fernet(key)
        return key
    except (ValueError, TypeError):
        return base64.urlsafe_b64encode(hashlib.sha256(key).digest())


def _load_or_create_key() -> bytes:
    env_key = os.getenv("APP_ENCRYPTION_KEY")
    if env_key and env_key.strip():
        return _normalize_key(env_key)

    if _is_production():
        raise MissingEncryptionKeyError(
            "APP_ENCRYPTION_KEY must be set when APP_ENV=production."
        )

    if _KEY_FILE.exists():
        return _KEY_FILE.read_bytes().strip()

    key = Fernet.generate_key()
    _KEY_FILE.write_bytes(key)
    _KEY_FILE.chmod(0o600)
    return key


def _get_fernet() -> Fernet:
    global _fernet
    if _fernet is None:
        _fernet = Fernet(_load_or_create_key())
    return _fernet


def validate_configuration() -> None:
    """Fail fast at startup instead of on the first encrypt/decrypt call."""
    _get_fernet()


def encrypt(value: str) -> str:
    return _get_fernet().encrypt(value.encode("utf-8")).decode("utf-8")


def decrypt(token: str) -> str | None:
    """Decrypt ``token``, or return None if it was encrypted under a different key."""
    try:
        return _get_fernet().decrypt(token.encode("utf-8")).decode("utf-8")
    except InvalidToken:
        return None
