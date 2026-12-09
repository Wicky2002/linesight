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


@dataclass(frozen=True)
class Settings:
    gemini_api_key: str | None = field(default_factory=lambda: os.getenv("GEMINI_API_KEY"))
    gemini_model: str = field(default_factory=lambda: os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite"))
    # Talk to Gemini over IPv4 only (fixes multi-minute hangs on networks with broken IPv6).
    gemini_force_ipv4: bool = field(default_factory=lambda: os.getenv("GEMINI_FORCE_IPV4", "1") == "1")
    cors_origins: list[str] = field(default_factory=lambda: _csv("CORS_ORIGINS", "http://localhost:5173"))
    firebase_project_id: str | None = field(default_factory=lambda: os.getenv("FIREBASE_PROJECT_ID"))
    # "firestore", "memory" (seeded in-process store for tests/offline demos), or "auto":
    # Firestore when FIREBASE_PROJECT_ID is set, otherwise memory.
    db_backend: str = field(default_factory=lambda: os.getenv("DB_BACKEND", "auto").lower())
    # Below this confidence an AI result goes to a person ("check by hand").
    min_confidence: float = field(default_factory=lambda: float(os.getenv("MIN_CONFIDENCE", "0.6")))
    # Variance-of-Laplacian below this means the photo is too blurry to judge.
    blur_threshold: float = field(default_factory=lambda: float(os.getenv("BLUR_THRESHOLD", "40")))


settings = Settings()
