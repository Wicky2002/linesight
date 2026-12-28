"""The demo style script: what it writes, and what it refuses to touch."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

from app.db import MemoryStore
from app.seed_data import load_into

ROOT = Path(__file__).resolve().parents[2]
MODEL = {"style_id": "ST-3001", "view": "front", "trained_on": 160, "threshold": 1.0, "network": {"dims": 64}}


@pytest.fixture
def script():
    spec = importlib.util.spec_from_file_location("demo_seam", ROOT / "backend/scripts/demo_seam.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_sample_photos_are_never_trained_on(script) -> None:
    names = [f"C_00_{i:03}" for i in range(1, 201)]
    train, held = script.split(names)
    assert len(train) == 160 and len(held) == 40
    assert script.SAMPLES <= set(held) and not set(train) & set(held)
    assert script.split(names) == (train, held)  # the same photos every time


def test_add_writes_only_its_own_documents(script) -> None:
    store = MemoryStore()
    load_into(store)
    watched = ("styles", "operations", "lines", "anomaly_models")
    before = {c: {d["id"]: d for d in store.query(c)} for c in watched}
    script.add(store, MODEL)
    script.add(store, MODEL)  # running it again replaces the same three
    new = {c: {d["id"] for d in store.query(c)} - set(before[c]) for c in watched}
    assert new == {"styles": {"ST-3001"}, "operations": {"op-31"}, "lines": set(), "anomaly_models": {"ST-3001-front"}}
    assert all(store.get(c, i) == doc for c, docs in before.items() for i, doc in docs.items())


def test_add_refuses_other_models_and_taken_ids(script) -> None:
    store = MemoryStore()
    with pytest.raises(ValueError, match="Not a full"):
        script.add(store, {**MODEL, "style_id": "ST-1042"})
    with pytest.raises(ValueError, match="Not a full"):
        script.add(store, {**MODEL, "network": None})
    store.set("styles", "ST-3001", {"name": "Someone's jacket"})
    with pytest.raises(ValueError, match="already something else"):
        script.add(store, MODEL)
    assert not store.query("anomaly_models")
