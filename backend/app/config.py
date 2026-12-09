"""Settings read from the environment (.env at the repo root or in backend/)."""

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

_BACKEND_DIR = Path(__file__).resolve().parent.parent
load_dotenv(_BACKEND_DIR / ".env")
load_dotenv(_BACKEND_DIR.parent / ".env")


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
    gemini_model: str = field(default_factory=lambda: os.getenv("GEMINI_MODEL", "gemini-flash-latest"))
    cors_origins: list[str] = field(default_factory=lambda: _csv("CORS_ORIGINS", "http://localhost:5173"))
    firebase_project_id: str | None = field(default_factory=lambda: os.getenv("FIREBASE_PROJECT_ID"))
    # Below this confidence an AI result goes to a person ("check by hand").
    min_confidence: float = field(default_factory=lambda: _float("MIN_CONFIDENCE", 0.6, 0, 1))
    # Frames per second Gemini samples from a time-study video. 1 is cheapest, 5 sees short
    # work elements best; 2 is the default trade-off (see app/time_study/gemini.py).
    time_study_fps: float = field(default_factory=lambda: _float("TIME_STUDY_FPS", 2.0, 0.1, 10))


settings = Settings()
