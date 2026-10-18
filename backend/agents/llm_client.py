"""Single OpenAI integration point for every LLM and embedding call.

All agents (schema tagging, report narrative, dataset chat) and the RAG
embedding index go through this module so model choice, retries, JSON parsing
and API-key usage tracking live in exactly one place.
"""

from __future__ import annotations

import json
import os
import re
import threading
from pathlib import Path

from dotenv import load_dotenv
from openai import (
    APIConnectionError,
    APITimeoutError,
    BadRequestError,
    InternalServerError,
    OpenAI,
    RateLimitError,
)

from agents.key_indicator import record as record_key_use
from api.services.request_context import get_api_key_override
from api.services.usage_budget import check_budget, record_usage

# Module constants below are read at import time, so load backend/.env first.
load_dotenv(Path(__file__).resolve().parent.parent / ".env")

OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-6-luna")
OPENAI_EMBEDDING_MODEL = os.getenv("RAG_EMBEDDING_MODEL", "text-embedding-3-small")
OPENAI_EMBEDDING_DIM = int(os.getenv("RAG_EMBEDDING_DIM", "1536"))
# Every call site parses strict JSON, so reasoning tokens are pure latency/cost.
OPENAI_REASONING_EFFORT = os.getenv("OPENAI_REASONING_EFFORT", "low")
OPENAI_TIMEOUT_SECONDS = float(os.getenv("OPENAI_TIMEOUT_SECONDS", "90"))
# The SDK retries 429/5xx/connection errors itself with exponential backoff.
OPENAI_MAX_RETRIES = int(os.getenv("OPENAI_MAX_RETRIES", "3"))

TRANSIENT_ERRORS = (RateLimitError, APIConnectionError, APITimeoutError, InternalServerError)

_client: OpenAI | None = None
_client_lock = threading.Lock()
# Request params this model has rejected with a 400; omitted from later calls.
_unsupported_params: set[str] = set()


def _make_client(api_key: str) -> OpenAI:
    return OpenAI(api_key=api_key, timeout=OPENAI_TIMEOUT_SECONDS, max_retries=OPENAI_MAX_RETRIES)


def get_openai_key() -> str | None:
    return get_api_key_override("openai") or os.getenv("OPENAI_API_KEY") or None


def get_openai_client() -> OpenAI:
    """Return the OpenAI client, or raise a controlled error if no key is set.

    A per-job user-supplied key always wins over the shared env key and is
    built fresh, never cached into the module-global client, so it can't leak
    into another user's job.
    """
    override = get_api_key_override("openai")
    if override:
        return _make_client(override)

    global _client
    with _client_lock:
        if _client is None:
            api_key = os.getenv("OPENAI_API_KEY")
            if not api_key:
                raise RuntimeError("OPENAI_API_KEY is not set")
            _client = _make_client(api_key)
        return _client


_TRAILING_COMMA_RE = re.compile(r",(\s*[}\]])")


def _loads_lenient(text: str) -> dict:
    """json.loads, retrying once with trailing commas stripped (a common LLM slip)."""
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        repaired = _TRAILING_COMMA_RE.sub(r"\1", text)
        if repaired != text:
            return json.loads(repaired)
        raise


def parse_json_response(raw_text: str) -> dict:
    """Parse a model response that may contain raw JSON or a fenced code block."""
    if "```" in raw_text:
        for part in raw_text.split("```"):
            part = part.strip()
            if part.startswith("json"):
                part = part[4:].strip()
            try:
                return _loads_lenient(part)
            except Exception:
                continue
        raise json.JSONDecodeError("No valid JSON block found", raw_text, 0)

    try:
        return _loads_lenient(raw_text)
    except json.JSONDecodeError:
        start = raw_text.find("{")
        end = raw_text.rfind("}")
        if start != -1 and end != -1 and end > start:
            return _loads_lenient(raw_text[start:end + 1])
        raise


def _rejected_param(exc: BadRequestError, candidates: list[str]) -> str | None:
    text = str(exc).lower()
    for name in candidates:
        if name in text:
            return name
    return None


def _create_completion(client: OpenAI, *, system_prompt: str, user_content: str,
                       max_tokens: int, temperature: float | None, json_mode: bool):
    """Create a chat completion, dropping any optional param the model rejects."""
    optional = ["temperature", "reasoning_effort", "response_format"]
    for _ in range(len(optional) + 2):
        kwargs: dict = {
            "model": OPENAI_MODEL,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_content},
            ],
        }
        if "max_completion_tokens" in _unsupported_params:
            kwargs["max_tokens"] = max_tokens
        else:
            kwargs["max_completion_tokens"] = max_tokens
        if temperature is not None and "temperature" not in _unsupported_params:
            kwargs["temperature"] = temperature
        if OPENAI_REASONING_EFFORT and "reasoning_effort" not in _unsupported_params:
            kwargs["reasoning_effort"] = OPENAI_REASONING_EFFORT
        if json_mode and "response_format" not in _unsupported_params:
            kwargs["response_format"] = {"type": "json_object"}
        try:
            return client.chat.completions.create(**kwargs)
        except BadRequestError as exc:
            rejected = _rejected_param(exc, ["max_completion_tokens", *optional])
            if rejected is None or rejected in _unsupported_params:
                raise
            print(f"[LLM] {OPENAI_MODEL} rejected '{rejected}'; retrying without it")
            _unsupported_params.add(rejected)
    raise RuntimeError("OpenAI request kept being rejected after dropping unsupported parameters")


def _record_spend(model: str, response) -> None:
    usage = getattr(response, "usage", None)
    record_usage(
        model,
        getattr(usage, "prompt_tokens", 0) or 0,
        getattr(usage, "completion_tokens", 0) or 0,
    )


def chat_json(*, system_prompt: str, user_content: str, max_tokens: int,
              temperature: float | None = 0.2, agent_label: str = "LLM",
              purpose: str = "") -> dict:
    """Ask the model for a JSON object and return it parsed.

    Raises ``json.JSONDecodeError`` when the reply isn't parseable (callers
    use that to retry with smaller batches), ``BudgetExceededError`` when a
    spend cap is reached, and any API error otherwise.
    """
    check_budget()
    response = _create_completion(
        get_openai_client(), system_prompt=system_prompt, user_content=user_content,
        max_tokens=max_tokens, temperature=temperature, json_mode=True,
    )
    record_key_use(
        agent_label, "OpenAI", key=get_openai_key(),
        purpose=purpose or "LLM call", model=OPENAI_MODEL,
    )
    _record_spend(OPENAI_MODEL, response)
    choice = response.choices[0]
    raw_text = (choice.message.content or "").strip()
    try:
        return parse_json_response(raw_text)
    except json.JSONDecodeError:
        print(f"[LLM] JSON parse failed: finish_reason={choice.finish_reason} "
              f"raw_len={len(raw_text)} preview={raw_text[:200]!r}")
        raise


def embed_batch(texts: list[str], agent_label: str = "RAG", purpose: str = "embeddings") -> list[list[float]]:
    """Embed one batch of texts; the SDK handles 429/5xx backoff."""
    kwargs: dict = {"model": OPENAI_EMBEDDING_MODEL, "input": texts}
    if OPENAI_EMBEDDING_MODEL.startswith("text-embedding-3"):
        kwargs["dimensions"] = OPENAI_EMBEDDING_DIM
    check_budget()
    response = get_openai_client().embeddings.create(**kwargs)
    record_key_use(
        agent_label, "OpenAI", key=get_openai_key(),
        purpose=purpose, model=OPENAI_EMBEDDING_MODEL,
    )
    _record_spend(OPENAI_EMBEDDING_MODEL, response)
    return [item.embedding for item in sorted(response.data, key=lambda d: d.index)]
