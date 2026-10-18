"""Signup, login, logout, and session-verification routes backed by PostgreSQL.

Login/signup issue an opaque bearer token (stored server-side in the sessions
table) that the frontend attaches as ``Authorization: Bearer <token>`` on every
subsequent request. ``get_current_user`` is the shared FastAPI dependency other
routers use to identify the caller and scope data (jobs, chat, reports) to them.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status

from api.config import Settings, get_settings
from api.models.schemas import AuthLoginRequest, AuthResponse, AuthSignupRequest, AuthUser
from api.services.auth_store import PostgresAuthStore, get_shared_auth_store
from api.services.rate_limit import SlidingWindowLimiter, TooManyAttemptsError

router = APIRouter(prefix="/api/auth", tags=["auth"])

_limiters: dict[str, SlidingWindowLimiter] = {}


def _limiter(name: str, max_events: int, window_seconds: int) -> SlidingWindowLimiter:
    limiter = _limiters.get(name)
    if limiter is None or limiter.max_events != max_events or limiter.window != window_seconds:
        limiter = SlidingWindowLimiter(max_events, window_seconds)
        _limiters[name] = limiter
    return limiter


def reset_rate_limiters() -> None:
    _limiters.clear()


def _client_ip(request: Request, settings: Settings) -> str:
    if settings.trust_proxy_headers:
        forwarded = request.headers.get("x-forwarded-for")
        if forwarded:
            return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def _too_many(exc: TooManyAttemptsError) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        detail="Too many attempts. Please try again later.",
        headers={"Retry-After": str(exc.retry_after)},
    )


def get_auth_store(settings: Settings = Depends(get_settings)) -> PostgresAuthStore:
    if not settings.database_url:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Database is not configured.")
    return get_shared_auth_store(settings)


def _bearer_token(authorization: str | None) -> str | None:
    if authorization and authorization.lower().startswith("bearer "):
        return authorization[7:].strip() or None
    return None


def get_current_user(
    authorization: str | None = Header(default=None),
    store: PostgresAuthStore = Depends(get_auth_store),
) -> AuthUser:
    # A plain ``def`` dependency: FastAPI runs it in the threadpool, so the
    # synchronous database lookup never blocks the event loop. Only the
    # ``Authorization`` header is accepted — session tokens never travel in URLs.
    raw_token = _bearer_token(authorization)
    if raw_token is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated.")
    user = store.get_user_by_token(raw_token)
    if user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired session.")
    return AuthUser(**user)


def get_optional_user(
    authorization: str | None = Header(default=None),
    settings: Settings = Depends(get_settings),
) -> AuthUser | None:
    """Identify the caller when possible, but never 401.

    For endpoints that work anonymously and only *personalize* when a valid
    session is present (e.g. the manual LLM connectivity test, which should
    check the signed-in user's saved keys rather than only the shared ones).
    Any failure — no DB, missing/bad token, store error — resolves to ``None``.
    """
    raw = _bearer_token(authorization)
    if not settings.database_url or not raw:
        return None
    try:
        user = get_shared_auth_store(settings).get_user_by_token(raw)
    except Exception:  # noqa: BLE001 — anonymous is always an acceptable fallback here
        return None
    return AuthUser(**user) if user else None


@router.post("/signup", response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
def signup(
    payload: AuthSignupRequest,
    request: Request,
    store: PostgresAuthStore = Depends(get_auth_store),
    settings: Settings = Depends(get_settings),
) -> AuthResponse:
    limiter = _limiter("signup", settings.signup_max_per_window, settings.signup_window_seconds)
    ip_key = f"ip:{_client_ip(request, settings)}"
    try:
        limiter.check(ip_key)
    except TooManyAttemptsError as exc:
        raise _too_many(exc) from exc
    limiter.record(ip_key)

    try:
        user = store.create_user(payload.name, payload.email, payload.password)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    token = store.create_session(user["user_id"])
    return AuthResponse(message="Account created.", user=user, token=token)


@router.post("/login", response_model=AuthResponse)
def login(
    payload: AuthLoginRequest,
    request: Request,
    store: PostgresAuthStore = Depends(get_auth_store),
    settings: Settings = Depends(get_settings),
) -> AuthResponse:
    limiter = _limiter("login", settings.login_max_failures, settings.login_window_seconds)
    ip_key = f"ip:{_client_ip(request, settings)}"
    email_key = f"email:{payload.email.strip().lower()}"
    try:
        limiter.check(ip_key)
        limiter.check(email_key)
    except TooManyAttemptsError as exc:
        raise _too_many(exc) from exc

    user = store.authenticate_user(payload.email, payload.password)
    if user is None:
        limiter.record(ip_key)
        limiter.record(email_key)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid email or password.")

    limiter.reset(email_key)
    token = store.create_session(user["user_id"])
    return AuthResponse(message="Signed in.", user=user, token=token)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    authorization: str | None = Header(default=None),
    store: PostgresAuthStore = Depends(get_auth_store),
) -> None:
    """Invalidate the caller's bearer token server-side. Always succeeds."""
    if authorization and authorization.lower().startswith("bearer "):
        raw = authorization[7:].strip()
        if raw:
            store.delete_session(raw)
    return None
