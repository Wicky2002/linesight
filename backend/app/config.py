"""Settings read from the environment (.env at the repo root or in backend/)."""

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

_BACKEND_DIR = Path(__file__).resolve().parent.parent
load_dotenv(_BACKEND_DIR / ".env")
load_dotenv(_BACKEND_DIR.parent / ".env")

ROAR_BASE_URL = "https://api.roar-ai.com/v1"


def _csv(name: str, default: str) -> list[str]:
    return [v.strip() for v in os.getenv(name, default).split(",") if v.strip()]


def _float(name: str, default: float, low: float, high: float) -> float:
    """A number setting; blank means the default, anything else must be a number in [low, high]."""
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        raise ValueError(f"{name} must be a number, not '{raw}'") from None
    if not low <= value <= high:
        raise ValueError(f"{name} must be between {low:g} and {high:g}, not {value:g}")
    return value


@dataclass(frozen=True)
class Settings:
    gemini_api_key: str | None = field(default_factory=lambda: os.getenv("GEMINI_API_KEY"))
    gemini_model: str = field(default_factory=lambda: os.getenv("GEMINI_MODEL", "gemini-3.8-flash"))
    # Used once when the main model is too slow or still returns 429/503 after retries. Empty = no fallback.
    gemini_fallback_model: str = field(
        default_factory=lambda: os.getenv("GEMINI_FALLBACK_MODEL", "gemini-3.5-flash-lite").strip()
    )
    # Second route to the main model, through Roar AI, for when Google is busy or slow. Empty key = off.
    roar_api_key: str = field(default_factory=lambda: os.getenv("ROAR_API_KEY", "").strip())
    roar_base_url: str = field(default_factory=lambda: os.getenv("ROAR_BASE_URL", "").strip() or ROAR_BASE_URL)
    # Model for the photo quality check; empty = GEMINI_MODEL. Fine stitch faults need a stronger vision model.
    quality_model: str = field(default_factory=lambda: os.getenv("QUALITY_MODEL", ""))
    # How many times to ask for a garment's points of measure (at once, 1-5). Two answers must agree;
    # 1 = ask once, as before, with no second opinion.
    measure_asks: int = field(default_factory=lambda: int(_float("MEASURE_ASKS", 3, 1, 5)))
    # Talk to Gemini over IPv4 only (fixes multi-minute hangs on networks with broken IPv6).
    gemini_force_ipv4: bool = field(default_factory=lambda: os.getenv("GEMINI_FORCE_IPV4", "1") == "1")
    # Same fix for every other connection (Firebase Auth, Firestore, Google sign-in): see app/net.py.
    force_ipv4: bool = field(default_factory=lambda: os.getenv("FORCE_IPV4", "1") == "1")
    cors_origins: list[str] = field(default_factory=lambda: _csv("CORS_ORIGINS", "http://localhost:5173"))
    firebase_project_id: str | None = field(default_factory=lambda: os.getenv("FIREBASE_PROJECT_ID"))
    # "firestore", "memory" (seeded in-process store for tests/offline demos), or "auto":
    # Firestore when FIREBASE_PROJECT_ID is set, otherwise memory.
    db_backend: str = field(default_factory=lambda: os.getenv("DB_BACKEND", "auto").lower())
    # Below this confidence an AI result goes to a person ("check by hand").
    min_confidence: float = field(default_factory=lambda: _float("MIN_CONFIDENCE", 0.6, 0, 1))
    # Variance-of-Laplacian below this means the photo is too blurry to judge.
    blur_threshold: float = field(default_factory=lambda: float(os.getenv("BLUR_THRESHOLD", "40")))
    # Side of the printed mat markers in cm. 12 when printed at 100%; set e.g. 11.4 if the printer shrank
    # the sheets to 95% (the 20 cm line then measures 19 cm).
    mat_marker_cm: float = field(default_factory=lambda: _float("MAT_MARKER_CM", 12.0, 5.0, 20.0))
    # "firebase": every protected request needs a Firebase ID token (Authorization: Bearer ...).
    # "dev": ALSO accepts an X-Dev-User: <users doc id> header. Local testing only, never deploy it.
    auth_mode: str = field(default_factory=lambda: os.getenv("AUTH_MODE", "firebase").lower())
    # Workflow agent: "adk" (Google ADK agent calls the tools, falls back to "direct" on error)
    # or "direct" (tools called in order, no LLM).
    agent_engine: str = field(default_factory=lambda: os.getenv("AGENT_ENGINE", "adk").lower())
    # Run limits per workflow.
    max_runs_per_day: int = field(default_factory=lambda: int(os.getenv("WORKFLOW_MAX_RUNS_PER_DAY", "20")))
    max_messages_per_run: int = field(default_factory=lambda: int(os.getenv("WORKFLOW_MAX_MESSAGES_PER_RUN", "5")))
    # Frames per second Gemini samples from a time-study video. 1 is cheapest, 5 sees short
    # work elements best; 2 is the default trade-off (see app/time_study/gemini.py).
    time_study_fps: float = field(default_factory=lambda: _float("TIME_STUDY_FPS", 2.0, 0.1, 10))

    # Alerts (#16). Secrets live only in .env. A channel with no settings is simply off:
    # its messages stay queued until it is set up.
    google_chat_webhook_url: str = field(default_factory=lambda: os.getenv("GOOGLE_CHAT_WEBHOOK_URL", "").strip())
    smtp_host: str = field(default_factory=lambda: os.getenv("SMTP_HOST", "smtp.gmail.com").strip())
    smtp_port: int = field(default_factory=lambda: int(os.getenv("SMTP_PORT") or "587"))
    smtp_user: str = field(default_factory=lambda: os.getenv("SMTP_USER", "").strip())
    smtp_password: str = field(default_factory=lambda: os.getenv("SMTP_PASSWORD", "").strip())
    # Every email alert goes here instead of the person's own address (e.g. the team's demo inbox).
    alert_email_to: str = field(default_factory=lambda: os.getenv("ALERT_EMAIL_TO", "").strip())
    # Cloud Scheduler sends this in X-Scheduler-Token when it calls POST /workflows/run-due.
    scheduler_token: str = field(default_factory=lambda: os.getenv("SCHEDULER_TOKEN", "").strip())
    # Gemini Live model for voice review of a time study (#24). Live model names change often:
    # check https://ai.google.dev/gemini-api/docs/models for one that supports the Live API.
    live_model: str = field(
        default_factory=lambda: os.getenv("GEMINI_LIVE_MODEL", "gemini-2.5-flash-native-audio-preview-09-2025")
    )
    # Model Armor template for screening what managers type (#18), e.g.
    # projects/<p>/locations/us-central1/templates/<t>. Empty = local prompt-injection check only.
    model_armor_template: str = field(default_factory=lambda: os.getenv("MODEL_ARMOR_TEMPLATE", "").strip())
    # Cloud Storage bucket for big time-study videos: the browser PUTs them there with a signed URL,
    # because Cloud Run and Hosting cap a request at 32 MB. Empty = videos go in the request (local use).
    upload_bucket: str = field(default_factory=lambda: os.getenv("UPLOAD_BUCKET", "").strip())
    # Seconds between in-process run-due checks; 0 = off (use Cloud Scheduler instead).
    scheduler_interval_s: int = field(default_factory=lambda: int(os.getenv("SCHEDULER_INTERVAL_S") or "0"))


settings = Settings()

if settings.force_ipv4:
    from app.net import prefer_ipv4

    prefer_ipv4()
