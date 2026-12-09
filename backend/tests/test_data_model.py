from datetime import date

from app.db import COLLECTIONS, MemoryStore, factory_yesterday
from app.seed_data import build


def test_seed_covers_known_collections_with_unique_ids() -> None:
    data = build(date(2026, 12, 8))
    for collection, docs in data.items():
        assert collection in COLLECTIONS
        ids = [d["id"] for d in docs]
        assert len(ids) == len(set(ids)), collection


def test_seed_is_for_yesterday(store: MemoryStore) -> None:
    yday = factory_yesterday()
    assert len(store.query("inspections", where=[("date", "==", yday)])) == 72
    assert {b["id"] for b in store.query("batches", where=[("status", "==", "fail")])} == {"B-102"}


def test_memory_store_query_and_merge() -> None:
    s = MemoryStore()
    s.set("lines", "L9", {"name": "Line 9", "workers": 5})
    s.set("lines", "L9", {"workers": 7}, merge=True)
    assert s.get("lines", "L9") == {"id": "L9", "name": "Line 9", "workers": 7}
    added = s.add("audit_log", {"action": "x"}, prefix="audit")
    assert added["id"].startswith("audit_") and added["created_at"]
    assert s.query("lines", where=[("workers", ">", 6)])[0]["id"] == "L9"
    assert s.query("lines", where=[("workers", ">", 7)]) == []


def test_unknown_collection_is_refused() -> None:
    import pytest

    with pytest.raises(ValueError):
        MemoryStore().get("nope", "1")
