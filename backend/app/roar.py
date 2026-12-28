"""Second route to the same Gemini model, through Roar AI's OpenAI-compatible API.

Off unless ROAR_API_KEY is set. `gemini.generate_json` uses it when Google itself is busy or slow,
before it settles for the smaller fallback model. Prompts and photos then pass through Roar AI.
"""

from __future__ import annotations

import base64
import json
from typing import Any

from app.config import settings


class RoarError(RuntimeError):
    """Roar AI did not give a usable answer. The message never contains the key or the prompt."""


def _content(item: Any) -> dict[str, Any]:
    """One prompt item (text or a google-genai image Part) in the OpenAI chat format."""
    if isinstance(item, str):
        return {"type": "text", "text": item}
    blob = getattr(item, "inline_data", None)
    if blob is None or not blob.data or not (blob.mime_type or "").startswith("image/"):
        raise RoarError("only text and photos can be sent through Roar AI")
    url = f"data:{blob.mime_type};base64,{base64.b64encode(blob.data).decode()}"
    return {"type": "image_url", "image_url": {"url": url, "detail": "high"}}


def generate_json(
    model: str, contents: list[Any], schema: dict[str, Any], system: str | None, limit_s: float
) -> dict[str, Any]:
    """Ask `model` once and return the JSON object it answers with. Raises RoarError on any problem."""
    import httpx

    messages: list[dict[str, Any]] = [{"role": "system", "content": system}] if system else []
    messages.append({"role": "user", "content": [_content(c) for c in contents]})
    try:
        response = httpx.post(
            f"{settings.roar_base_url.rstrip('/')}/chat/completions",
            headers={"Authorization": f"Bearer {settings.roar_api_key}"},
            json={
                "model": model,
                "messages": messages,
                "temperature": 0,
                "response_format": {"type": "json_schema", "json_schema": {"name": "answer", "schema": schema}},
            },
            timeout=limit_s,
        )
    except (httpx.HTTPError, httpx.InvalidURL, ValueError) as exc:  # ValueError: a key that cannot be a header
        raise RoarError(f"no answer from Roar AI ({type(exc).__name__})") from exc
    if response.status_code != 200:
        raise RoarError(f"Roar AI answered HTTP {response.status_code}")
    try:
        data = json.loads(response.json()["choices"][0]["message"]["content"])
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise RoarError("Roar AI did not return valid JSON") from exc
    if not isinstance(data, dict):
        raise RoarError("Roar AI returned JSON that is not an object")
    return data
