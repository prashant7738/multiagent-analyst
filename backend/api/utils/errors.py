"""Turn internal exceptions into messages that are safe to show to API clients.

Exception text can contain file paths, SQL, hostnames or fragments of API
responses, so it must stay in the server log. Clients get a friendly message
for failures we understand, or a generic one plus an ``error_id`` that ties the
report to the full traceback in the logs.
"""

from __future__ import annotations

import uuid

import pandas as pd


def new_error_id() -> str:
    return uuid.uuid4().hex[:8]


def public_error_message(exc: BaseException, error_id: str | None = None) -> str:
    """Client-safe description of ``exc``."""
    # Deferred: the budget module pulls in request context / DB helpers.
    from api.services.usage_budget import BudgetExceededError

    if isinstance(exc, BudgetExceededError):
        return str(exc)  # written for end users ("monthly limit reached…")
    if isinstance(exc, (pd.errors.EmptyDataError, pd.errors.ParserError, UnicodeDecodeError)):
        return "The file couldn't be read as a CSV. Check that it is a valid, UTF-8 encoded CSV file."
    if isinstance(exc, MemoryError):
        return "The dataset is too large to analyze with the available resources."
    suffix = f" (reference {error_id})" if error_id else ""
    return f"The analysis failed unexpectedly{suffix}. Please try again or contact support."
