"""Shared Gemini helper: one client, schema-enforced JSON out.

Tests replace `generate_json` with a fake, so nothing here runs without a key.
When the main model is still busy (429/503) after built-in retries, we try
`GEMINI_FALLBACK_MODEL` once and record which model answered in `last_model_used`.
"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from typing import Any

from app.config import settings

# Model that last successfully answered via generate_json (for the audit log).
last_model_used: str | None = None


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
    # "high demand" 503s / 429s Gemini returns at busy times.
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

    After the client's built-in retries, a remaining 429/503 tries `GEMINI_FALLBACK_MODEL`
    once (when set). `last_model_used` is the model that actually answered.
    """
    global last_model_used
    from google.genai import types

    primary = model or settings.gemini_model
    config = types.GenerateContentConfig(
        system_instruction=system,
        response_mime_type="application/json",
        response_json_schema=schema,
        temperature=0,
    )
    client = _client()

    try:
        response = client.models.generate_content(model=primary, contents=contents, config=config)
        last_model_used = primary
        return _parse_json_response(response)
    except GeminiError:
        raise
    except Exception as primary_exc:
        fallback = settings.gemini_fallback_model
        if not fallback or fallback == primary or not is_busy_error(primary_exc):
            raise GeminiError(f"Gemini call failed: {primary_exc}") from primary_exc
        try:
            response = client.models.generate_content(model=fallback, contents=contents, config=config)
            last_model_used = fallback
            return _parse_json_response(response)
        except GeminiError:
            raise
        except Exception as fallback_exc:
            raise GeminiError(f"Gemini call failed: {fallback_exc}") from fallback_exc
