import os

# Tests never touch Firestore or Gemini.
os.environ["DB_BACKEND"] = "memory"
os.environ["GEMINI_API_KEY"] = ""

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.db import MemoryStore, get_store  # noqa: E402
from app.main import app  # noqa: E402
from app.seed_data import load_into  # noqa: E402


@pytest.fixture
def store() -> MemoryStore:
    s = MemoryStore()
    load_into(s)
    return s


@pytest.fixture
def client(store: MemoryStore):
    app.dependency_overrides[get_store] = lambda: store
    yield TestClient(app)
    app.dependency_overrides.clear()
