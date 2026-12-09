"""Shared Gemini helper: one client, schema-enforced JSON out.

Tests replace `generate_json` with a fake, so nothing here runs without a key.
"""

from __future__ import annotations

import json
from functools import lru_cache
from typing import Any

from app.config import settings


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


def generate_json(
    contents: list[Any], schema: dict[str, Any], system: str | None = None, model: str | None = None
) -> dict[str, Any]:
    """Call Gemini with a JSON schema and return the parsed object."""
    from google.genai import types

    try:
        response = _client().models.generate_content(
            model=model or settings.gemini_model,
            contents=contents,
            config=types.GenerateContentConfig(
                system_instruction=system,
                response_mime_type="application/json",
                response_json_schema=schema,
                temperature=0,
            ),
        )
    except GeminiError:
        raise
    except Exception as exc:  # network, quota, safety block...
        raise GeminiError(f"Gemini call failed: {exc}") from exc
    try:
        data = json.loads(response.text or "")
    except json.JSONDecodeError as exc:
        raise GeminiError("Gemini did not return valid JSON") from exc
    if not isinstance(data, dict):
        raise GeminiError("Gemini returned JSON that is not an object")
    return data
