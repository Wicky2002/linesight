"""Shared Gemini helper: one client, schema-enforced JSON out.

Tests replace `generate_json` with a fake, so nothing here runs without a key.
When the main model is too slow, or still busy (429/503) after a few retries, we try
`GEMINI_FALLBACK_MODEL` once and record which model answered in `last_model_used`.
With `ROAR_API_KEY` set, the main model is first asked again through Roar AI (see app/roar.py).
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
from functools import lru_cache
from typing import Any

from app import roar
from app.config import settings

log = logging.getLogger(__name__)

# Time limits for `generate_json`, where a person is waiting for the answer. The main model gets the
# first part; the fallback gets whatever is left of the total. Retries and their waits count too.
MAIN_LIMIT_S = 30.0
TOTAL_LIMIT_S = 55.0
# With the Roar AI route on, three tries share the same total: Google until 20 s, Roar AI until 45 s,
# then the fallback model.
MAIN_LIMIT_WITH_ROAR_S = 20.0
ROAR_LIMIT_S = 45.0
# Gemini rejects a deadline shorter than this.
MIN_CALL_S = 10.0
# Waits between tries while a model is busy: 5 tries at most.
BUSY_WAITS_S = (1.0, 2.0, 4.0, 8.0)

# Model that last successfully answered via generate_json (for the audit log).
last_model_used: str | None = None
# The same per thread, for callers that ask several times at once.
_answered = threading.local()


def _record(model: str) -> None:
    global last_model_used
    last_model_used = _answered.model = model


def answered_by() -> str | None:
    """The model that last answered `generate_json` on this thread."""
    return getattr(_answered, "model", None)


class GeminiError(RuntimeError):
    """Gemini is not configured, failed, or returned something that is not the JSON we asked for."""


@lru_cache(maxsize=1)
def _client():
    """Shared client for synchronous calls."""
    return new_client()


def new_client():
    """A fresh client. Use one per ADK run: its async connections belong to that run's event loop."""
    if not settings.gemini_api_key:
        raise GeminiError("GEMINI_API_KEY is not set. Copy .env.example to .env and add your key.")
    from google import genai
    from google.genai import types

    # Fail after 90 s instead of hanging the request (milliseconds), and retry the
    # "high demand" 503s / 429s Gemini returns at busy times. The SDK also retries timeouts, each
    # with a new 90 s, so `generate_json` sets its own shorter limits (see `_call`).
    http_options = types.HttpOptions(
        timeout=90_000,
        retry_options=types.HttpRetryOptions(
            attempts=5, initial_delay=1.0, max_delay=8.0, http_status_codes=[429, 503]
        ),
    )
    if settings.gemini_force_ipv4:
        # Some home/ISP networks advertise IPv6 but drop it, which makes every new connection
        # hang for minutes before falling back. Binding to 0.0.0.0 makes httpx use IPv4 only.
        import httpx

        http_options.client_args = {"transport": httpx.HTTPTransport(local_address="0.0.0.0")}
        http_options.async_client_args = {"transport": httpx.AsyncHTTPTransport(local_address="0.0.0.0")}
    return genai.Client(api_key=settings.gemini_api_key, http_options=http_options)


def live_token(model: str, minutes: int = 15) -> str:
    """A one-use ephemeral token for a browser Gemini Live session, locked to `model`.

    The real API key never leaves the server. The browser must start the session within a minute.
    """
    if not settings.gemini_api_key:
        raise GeminiError("GEMINI_API_KEY is not set. Copy .env.example to .env and add your key.")
    from datetime import UTC, datetime, timedelta

    from google import genai

    now = datetime.now(UTC)
    http_options: dict = {"api_version": "v1alpha"}
    if settings.gemini_force_ipv4:
        import httpx

        http_options["client_args"] = {"transport": httpx.HTTPTransport(local_address="0.0.0.0")}
    client = genai.Client(api_key=settings.gemini_api_key, http_options=http_options)
    try:
        token = client.auth_tokens.create(
            config={
                "uses": 1,
                "expire_time": now + timedelta(minutes=minutes),
                "new_session_expire_time": now + timedelta(minutes=1),
                "live_connect_constraints": {"model": model},
                "http_options": {"api_version": "v1alpha"},
            }
        )
    except Exception as exc:
        raise GeminiError(f"Could not start a Gemini Live session: {exc}") from exc
    return token.name


def image_part(data: bytes, mime_type: str, high_res: bool = False):
    from google.genai import types

    part = types.Part.from_bytes(data=data, mime_type=mime_type)
    if high_res:  # more image tokens, so fine detail like single stitches survives
        part.media_resolution = types.PartMediaResolution(level="MEDIA_RESOLUTION_HIGH")
    return part


def _status_code(exc: BaseException) -> int | None:
    """Best-effort HTTP status from a google-genai / httpx error."""
    for attr in ("code", "status_code", "status"):
        value = getattr(exc, attr, None)
        if isinstance(value, int):
            return value
        if isinstance(value, str) and value.isdigit():
            return int(value)
    response = getattr(exc, "response", None)
    if response is not None:
        code = getattr(response, "status_code", None)
        if isinstance(code, int):
            return code
    match = re.search(r"\b(429|503)\b", str(exc))
    return int(match.group(1)) if match else None


def is_busy_error(exc: BaseException) -> bool:
    """True when the model is overloaded or the free-tier quota is exhausted."""
    code = _status_code(exc)
    if code in (429, 503):
        return True
    text = str(exc).lower()
    return any(
        needle in text
        for needle in (
            "high demand",
            "resource exhausted",
            "quota exceeded",
            "too many requests",
            "unavailable",
        )
    )


def _is_a(exc: BaseException, *names: str) -> bool:
    """Match by class name: the SDK uses httpx or httpx2, whose exceptions are not related."""
    return any(cls.__name__ in names for cls in type(exc).__mro__)


def is_timeout_error(exc: BaseException) -> bool:
    """True when the model took too long: Gemini gave up (504) or our own client did."""
    return (
        _status_code(exc) == 504
        or _is_a(exc, "TimeoutException", "TimeoutError")
        or "deadline_exceeded" in str(exc).lower()
    )


def _call(client: Any, model: str, contents: list[Any], config: Any, deadline: float, retry_busy: bool = True) -> Any:
    """Call one model, retrying while it is busy, and stop by `deadline` (time.monotonic).

    A timeout is not retried. SDK retries are off here: they would restart the time limit each time.
    """
    from google.genai import types

    for wait in (*BUSY_WAITS_S, None):
        limit_s = max(deadline - time.monotonic(), MIN_CALL_S)
        http_options = types.HttpOptions(timeout=int(limit_s * 1000), retry_options=types.HttpRetryOptions(attempts=1))
        try:
            return client.models.generate_content(
                model=model, contents=contents, config=config.model_copy(update={"http_options": http_options})
            )
        except Exception as exc:
            busy = is_busy_error(exc) and retry_busy
            retry = not is_timeout_error(exc) and (busy or _is_a(exc, "ConnectError"))
            if not retry or wait is None or deadline - time.monotonic() - wait < MIN_CALL_S:
                raise
        time.sleep(wait)


def _parse_json_response(response: Any) -> dict[str, Any]:
    try:
        data = json.loads(response.text or "")
    except json.JSONDecodeError as exc:
        raise GeminiError("Gemini did not return valid JSON") from exc
    if not isinstance(data, dict):
        raise GeminiError("Gemini returned JSON that is not an object")
    return data


def generate_json(
    contents: list[Any], schema: dict[str, Any], system: str | None = None, model: str | None = None
) -> dict[str, Any]:
    """Call Gemini with a JSON schema and return the parsed object.

    If the main model times out, or is still busy (429/503) after retries, `GEMINI_FALLBACK_MODEL`
    is tried once (when set). With `ROAR_API_KEY` set, a busy or slow main model is first asked once
    more through Roar AI, without the retries. All of it stays within about `TOTAL_LIMIT_S`.
    `last_model_used` is the model that actually answered, and says so if it came through Roar AI.
    """
    from google.genai import types

    primary = model or settings.gemini_model
    config = types.GenerateContentConfig(
        system_instruction=system,
        response_mime_type="application/json",
        response_json_schema=schema,
        temperature=0,
    )
    client = _client()
    fallback = settings.gemini_fallback_model
    has_fallback = bool(fallback) and fallback != primary
    has_roar = bool(settings.roar_api_key)
    started = time.monotonic()

    try:
        if has_roar:
            main_limit = MAIN_LIMIT_WITH_ROAR_S
        else:
            main_limit = MAIN_LIMIT_S if has_fallback else TOTAL_LIMIT_S
        response = _call(client, primary, contents, config, started + main_limit, retry_busy=not has_roar)
        _record(primary)
        return _parse_json_response(response)
    except GeminiError:
        raise
    except Exception as primary_exc:
        slow_or_busy = is_busy_error(primary_exc) or is_timeout_error(primary_exc)
        if has_roar and slow_or_busy:
            deadline = started + (ROAR_LIMIT_S if has_fallback else TOTAL_LIMIT_S)
            try:
                data = roar.generate_json(
                    primary, contents, schema, system, max(deadline - time.monotonic(), MIN_CALL_S)
                )
                _record(f"{primary} (Roar AI)")
                return data
            except roar.RoarError as roar_exc:
                log.warning("Second route to %s failed: %s", primary, roar_exc)
        if not has_fallback or not slow_or_busy:
            raise GeminiError(f"Gemini call failed: {primary_exc}") from primary_exc
        try:
            response = _call(client, fallback, contents, config, started + TOTAL_LIMIT_S)
            _record(fallback)
            return _parse_json_response(response)
        except GeminiError:
            raise
        except Exception as fallback_exc:
            raise GeminiError(f"Gemini call failed: {fallback_exc}") from fallback_exc
