import os

# Tests never touch Firestore, Firebase Auth or Gemini.
os.environ["DB_BACKEND"] = "memory"
os.environ["GEMINI_API_KEY"] = ""
os.environ["AUTH_MODE"] = "firebase"
os.environ["AGENT_ENGINE"] = "direct"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import auth  # noqa: E402
from app.db import MemoryStore, get_store  # noqa: E402
from app.main import app  # noqa: E402
from app.seed_data import load_into  # noqa: E402


def bearer(role: str | None) -> dict[str, str]:
    """Headers for a signed-in test user with this role (None = signed in, no role)."""
    return {"Authorization": f"Bearer good-{role or 'none'}"}


def _fake_verify(token: str) -> dict:
    if not token.startswith("good-"):
        raise ValueError("bad token")
    role = token.removeprefix("good-")
    claims = {"uid": f"t-{role}", "email": f"{role}@test.dev"}
    if role != "none":
        claims["role"] = role
    return claims


@pytest.fixture(autouse=True)
def fake_firebase_auth(monkeypatch):
    monkeypatch.setattr(auth, "verify_token", _fake_verify)


@pytest.fixture
def store() -> MemoryStore:
    s = MemoryStore()
    load_into(s)
    return s


@pytest.fixture
def client(store: MemoryStore):
    """Signed in as a manager unless a test passes other headers."""
    app.dependency_overrides[get_store] = lambda: store
    yield TestClient(app, headers=bearer("manager"))
    app.dependency_overrides.clear()


@pytest.fixture
def anon(store: MemoryStore):
    """Not signed in."""
    app.dependency_overrides[get_store] = lambda: store
    yield TestClient(app)
    app.dependency_overrides.clear()
