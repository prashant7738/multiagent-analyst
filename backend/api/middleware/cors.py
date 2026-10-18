"""CORS configuration for the React/Vite frontend.

Origins come from ``API_CORS_ORIGINS`` (comma-separated). Development defaults to
the local Vite/preview ports; production refuses a wildcard (see ``api.config``).
Authentication uses a bearer token in the ``Authorization`` header — never
cookies — so credentialed cross-origin requests are deliberately not allowed.
"""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from api.config import get_settings

ALLOWED_METHODS = ["GET", "HEAD", "POST", "PUT", "DELETE", "OPTIONS"]
ALLOWED_HEADERS = ["Authorization", "Content-Type"]


def configure_cors(app: FastAPI) -> None:
    """Attach the CORS middleware using configured origins."""
    settings = get_settings()

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=False,
        allow_methods=ALLOWED_METHODS,
        allow_headers=ALLOWED_HEADERS,
        expose_headers=["Content-Type", "Cache-Control", "Retry-After"],
        max_age=600,
    )
