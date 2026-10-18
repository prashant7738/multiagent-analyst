"""Short-lived signed tickets for URLs that cannot carry an ``Authorization`` header.

``EventSource`` (SSE) and ``<img src>`` can't attach headers. Instead of putting
the long-lived session token in the URL (where it lands in logs, history and
referrers), the API hands out a ticket that is:

* scoped to one resource (``stream:<job_id>`` or ``plot:<path>``),
* time-limited, and
* an HMAC over ``scope|expiry`` — stateless, so nothing is stored server-side.

A leaked ticket therefore exposes one job's stream or one chart, briefly.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
import re
import secrets
import time
from typing import Any
from urllib.parse import quote

STREAM_TICKET_TTL_SECONDS = 10 * 60
PLOT_TICKET_TTL_SECONDS = 6 * 60 * 60

_PLOT_URL = re.compile(r"^/plots/(?P<path>[^?#]+)$")
_signing_key: bytes | None = None


def _derive(secret: str) -> bytes:
    return hashlib.sha256(b"analyzeai-ticket-v1|" + secret.encode("utf-8")).digest()


def get_signing_key() -> bytes:
    """``APP_SIGNING_KEY``, else derived from ``APP_ENCRYPTION_KEY``, else random per process.

    The random fallback keeps development working out of the box; tickets simply
    stop validating after a restart (clients fetch new ones). Production always
    has ``APP_ENCRYPTION_KEY`` (enforced at startup), so keys are stable there.
    """
    global _signing_key
    if _signing_key is None:
        secret = os.getenv("APP_SIGNING_KEY") or os.getenv("APP_ENCRYPTION_KEY")
        _signing_key = _derive(secret) if secret else secrets.token_bytes(32)
    return _signing_key


def _mac(scope: str, expires_at: int) -> str:
    digest = hmac.new(get_signing_key(), f"{scope}|{expires_at}".encode("utf-8"), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")


def issue(scope: str, ttl_seconds: int, now: float | None = None) -> str:
    expires_at = int((time.time() if now is None else now) + ttl_seconds)
    return f"{expires_at}.{_mac(scope, expires_at)}"


def verify(scope: str, ticket: str | None, now: float | None = None) -> bool:
    if not ticket or "." not in ticket:
        return False
    raw_expiry, _, signature = ticket.partition(".")
    try:
        expires_at = int(raw_expiry)
    except ValueError:
        return False
    if expires_at < (time.time() if now is None else now):
        return False
    return hmac.compare_digest(_mac(scope, expires_at), signature)


def stream_scope(job_id: str) -> str:
    return f"stream:{job_id}"


def plot_scope(path: str) -> str:
    return f"plot:{path}"


def sign_plot_url(url: str, charts_dir: Any = None, job_id: str | None = None) -> str:
    """Append a signature to a ``/plots/<path>`` URL; any other string is returned unchanged.

    Older jobs stored flat chart URLs although the files now live in a per-job
    folder; when ``charts_dir``/``job_id`` are given, such URLs are repointed to
    the per-job file if that is the one that exists.
    """
    match = _PLOT_URL.match(url)
    if not match:
        return url
    rel = match.group("path")
    if charts_dir is not None and job_id and "/" not in rel:
        if not (charts_dir / rel).exists() and (charts_dir / job_id / rel).exists():
            rel = f"{job_id}/{rel}"
    return f"/plots/{quote(rel, safe='/')}?sig={issue(plot_scope(rel), PLOT_TICKET_TTL_SECONDS)}"


def sign_plot_urls(value: Any, charts_dir: Any = None, job_id: str | None = None) -> Any:
    """Return a copy of ``value`` with every ``/plots/...`` string signed."""
    if isinstance(value, str):
        return sign_plot_url(value, charts_dir, job_id)
    if isinstance(value, dict):
        return {k: sign_plot_urls(v, charts_dir, job_id) for k, v in value.items()}
    if isinstance(value, list):
        return [sign_plot_urls(v, charts_dir, job_id) for v in value]
    return value
