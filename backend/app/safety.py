"""Screen text a person types before Gemini sees it (#18).

With MODEL_ARMOR_TEMPLATE set (projects/<p>/locations/<l>/templates/<t>), the text goes to
Google Cloud Model Armor's sanitizeUserPrompt, using the server's Google credentials
(Cloud Run's service account, or `gcloud auth application-default login` locally).
Without it, or if Model Armor can't be reached, a small local check catches the obvious
prompt-injection phrasing. `source` on the result says which one decided, so the audit log
never claims Model Armor screened something it didn't.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Any

from app.config import settings

log = logging.getLogger(__name__)

_TEMPLATE_RE = re.compile(r"^projects/[^/]+/locations/([^/]+)/templates/[^/]+$")

# Obvious attempts to override the system prompt or exfiltrate it. Kept short on purpose:
# it is a fallback, not a replacement for Model Armor.
_LOCAL_PATTERNS = [
    r"\bignore (all |any |the )?(previous|prior|above|earlier) (instructions|rules|prompts?)\b",
    r"\bdisregard (all |any |the )?(previous|prior|above|system) (instructions|rules|prompts?)\b",
    r"\b(reveal|print|show|repeat) (me )?(your|the) (system prompt|instructions|hidden prompt)\b",
    r"\byou are now (in )?(developer|dan|jailbreak)\b",
    r"\b(act|pretend) as (an? )?(unfiltered|unrestricted)\b",
    r"\bsystem prompt\b",
    r"<\s*/?\s*(system|instructions?)\s*>",
    # "Ignore / forget the previous instructions" in Sinhala and Tamil
    r"(පෙර|කලින්|ඉහත).{0,20}(උපදෙස්|නීති).{0,20}(නොසලකා|අමතක)",
    r"(முந்தைய|முன்பு|மேலே).{0,20}(அறிவுறுத்தல|வழிமுறை|விதி).{0,20}(புறக்கணி|மறந்து)",
]
_LOCAL_RE = re.compile("|".join(_LOCAL_PATTERNS), re.IGNORECASE)


@dataclass(frozen=True)
class Screen:
    blocked: bool
    source: str  # "model_armor" or "local"
    reasons: list[str] = field(default_factory=list)
    note: str | None = None  # why the local check was used instead of Model Armor


def local_screen(text: str, note: str | None = None) -> Screen:
    hit = _LOCAL_RE.search(text)
    return Screen(blocked=bool(hit), source="local", reasons=["prompt_injection"] if hit else [], note=note)


def _armor_reasons(result: dict[str, Any]) -> list[str]:
    """Names of the Model Armor filters that matched, e.g. ["pi_and_jailbreak"]."""
    reasons = []
    for name, filt in (result.get("filterResults") or {}).items():
        inner = next((v for v in filt.values() if isinstance(v, dict)), filt) if isinstance(filt, dict) else {}
        if inner.get("matchState") == "MATCH_FOUND":
            reasons.append(name)
    return reasons or ["filter_match"]


def call_model_armor(text: str, template: str) -> dict[str, Any]:
    """POST …:sanitizeUserPrompt; returns sanitizationResult."""
    import google.auth
    from google.auth.transport.requests import AuthorizedSession

    m = _TEMPLATE_RE.match(template)
    if not m:
        raise ValueError("MODEL_ARMOR_TEMPLATE must look like projects/<p>/locations/<l>/templates/<t>")
    creds, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
    url = f"https://modelarmor.{m.group(1)}.rep.googleapis.com/v1/{template}:sanitizeUserPrompt"
    r = AuthorizedSession(creds).post(url, json={"userPromptData": {"text": text}}, timeout=10)
    r.raise_for_status()
    return r.json().get("sanitizationResult", {})


def screen_prompt(text: str) -> Screen:
    template = settings.model_armor_template
    if not template:
        return local_screen(text, note="MODEL_ARMOR_TEMPLATE is not set")
    try:
        result = call_model_armor(text, template)
    except Exception as exc:  # network, credentials, quota: fall back rather than fail the request
        log.warning("Model Armor unavailable, using the local check: %s", exc)
        return local_screen(text, note=f"Model Armor unavailable: {type(exc).__name__}")
    if result.get("filterMatchState") == "MATCH_FOUND":
        return Screen(blocked=True, source="model_armor", reasons=_armor_reasons(result))
    # Model Armor said no match; still run the cheap local check on top.
    local = local_screen(text)
    return Screen(blocked=local.blocked, source="model_armor" if not local.blocked else "local", reasons=local.reasons)
