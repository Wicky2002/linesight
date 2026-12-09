"""Data access for every module.

Use `get_store()` and the small `Store` interface below, never the Firestore client
directly, so code runs the same against Firestore and the in-memory store that tests
and offline demos use. Field names and collections are documented in docs/data-model.md.

Conventions:
- Timestamps are ISO-8601 strings in UTC (`created_at`), so they sort as text and
  survive JSON round trips. Day-level fields (`date`) are "YYYY-MM-DD" in Sri Lanka time.
- Every document carries its own `id` field as well as being stored under that id.
"""

from __future__ import annotations

import copy
import threading
import uuid
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta, timezone
from functools import lru_cache
from typing import Any, Protocol

from app.config import settings

# Sri Lanka has no daylight saving, so a fixed offset is exact (and needs no tzdata on Windows).
FACTORY_TZ = timezone(timedelta(hours=5, minutes=30), name="Asia/Colombo")

COLLECTIONS = (
    "users",
    "lines",
    "styles",
    "operations",
    "time_studies",
    "line_plans",
    "inspections",
    "measurements",
    "batches",
    "workflows",
    "workflow_runs",
    "approvals",
    "messages",
    "tickets",
    "buyer_updates",
    "output_logs",
    "orders",
    "style_changes",
    "time_study_tasks",
    "anomaly_models",
    "audit_log",
)

Doc = dict[str, Any]
Filter = tuple[str, str, Any]  # (field, op, value); op is one of ==, !=, <, <=, >, >=, in


def now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def factory_today() -> str:
    return datetime.now(FACTORY_TZ).date().isoformat()


def factory_yesterday() -> str:
    return (datetime.now(FACTORY_TZ).date() - timedelta(days=1)).isoformat()


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


class Store(Protocol):
    def get(self, collection: str, doc_id: str) -> Doc | None: ...
    def set(self, collection: str, doc_id: str, data: Doc, merge: bool = False) -> Doc: ...
    def add(self, collection: str, data: Doc, prefix: str | None = None) -> Doc: ...
    def create(self, collection: str, doc_id: str, data: Doc) -> Doc | None:
        """Write a new document; None if `doc_id` already exists (atomic: one of two callers wins)."""
        ...

    def update_if(self, collection: str, doc_id: str, expect: Doc, data: Doc) -> Doc | None:
        """Merge `data` only if every field in `expect` still has that value (missing = None).

        Atomic: of two callers expecting the same values, one wins and the other gets None.
        Use it to claim work (a message to send, a scheduled run) when several may try."""
        ...

    def query(
        self,
        collection: str,
        where: Iterable[Filter] = (),
        order_by: str | None = None,
        limit: int | None = None,
    ) -> list[Doc]: ...


def _check(collection: str) -> None:
    if collection not in COLLECTIONS:
        raise ValueError(f"Unknown collection '{collection}'. Add it to COLLECTIONS and docs/data-model.md.")


_OPS = {
    "==": lambda a, b: a == b,
    "!=": lambda a, b: a != b,
    "<": lambda a, b: a is not None and a < b,
    "<=": lambda a, b: a is not None and a <= b,
    ">": lambda a, b: a is not None and a > b,
    ">=": lambda a, b: a is not None and a >= b,
    "in": lambda a, b: a in b,
}


class MemoryStore:
    """Thread-safe dict-backed store. Mirrors the Firestore subset we use."""

    def __init__(self) -> None:
        self._data: dict[str, dict[str, Doc]] = {c: {} for c in COLLECTIONS}
        self._lock = threading.Lock()

    def get(self, collection: str, doc_id: str) -> Doc | None:
        _check(collection)
        with self._lock:
            doc = self._data[collection].get(doc_id)
            return copy.deepcopy(doc) if doc else None

    def set(self, collection: str, doc_id: str, data: Doc, merge: bool = False) -> Doc:
        _check(collection)
        with self._lock:
            base = self._data[collection].get(doc_id, {}) if merge else {}
            doc = {**base, **copy.deepcopy(data), "id": doc_id}
            self._data[collection][doc_id] = doc
            return copy.deepcopy(doc)

    def add(self, collection: str, data: Doc, prefix: str | None = None) -> Doc:
        doc = {"created_at": now_iso(), **data}
        return self.set(collection, new_id(prefix or collection.rstrip("s")), doc)

    def create(self, collection: str, doc_id: str, data: Doc) -> Doc | None:
        _check(collection)
        with self._lock:
            if doc_id in self._data[collection]:
                return None
            doc = {**copy.deepcopy(data), "id": doc_id}
            self._data[collection][doc_id] = doc
            return copy.deepcopy(doc)

    def update_if(self, collection: str, doc_id: str, expect: Doc, data: Doc) -> Doc | None:
        _check(collection)
        with self._lock:
            doc = self._data[collection].get(doc_id)
            if doc is None or any(doc.get(k) != v for k, v in expect.items()):
                return None
            doc.update(copy.deepcopy(data))
            return copy.deepcopy(doc)

    def query(
        self,
        collection: str,
        where: Iterable[Filter] = (),
        order_by: str | None = None,
        limit: int | None = None,
    ) -> list[Doc]:
        _check(collection)
        filters = list(where)
        with self._lock:
            docs = [
                copy.deepcopy(d)
                for d in self._data[collection].values()
                if all(_OPS[op](d.get(f), v) for f, op, v in filters)
            ]
        if order_by:
            desc = order_by.startswith("-")
            key = order_by.lstrip("-")
            docs.sort(key=lambda d: (d.get(key) is None, d.get(key)), reverse=desc)
        return docs[:limit] if limit else docs


def firebase_app(project_id: str | None = None):
    """The default firebase-admin app (Firestore + Auth), created once."""
    import firebase_admin
    from firebase_admin import credentials

    if not firebase_admin._apps:
        project_id = project_id or settings.firebase_project_id
        options = {"projectId": project_id} if project_id else None
        firebase_admin.initialize_app(credentials.ApplicationDefault(), options)
    return firebase_admin.get_app()


class FirestoreStore:
    """Firestore via firebase-admin. Credentials come from GOOGLE_APPLICATION_CREDENTIALS."""

    def __init__(self, project_id: str | None) -> None:
        from firebase_admin import firestore

        firebase_app(project_id)
        self._db = firestore.client()

    def get(self, collection: str, doc_id: str) -> Doc | None:
        _check(collection)
        snap = self._db.collection(collection).document(doc_id).get()
        return snap.to_dict() if snap.exists else None

    def set(self, collection: str, doc_id: str, data: Doc, merge: bool = False) -> Doc:
        _check(collection)
        doc = {**data, "id": doc_id}
        ref = self._db.collection(collection).document(doc_id)
        ref.set(doc, merge=merge)
        return ref.get().to_dict() if merge else doc

    def add(self, collection: str, data: Doc, prefix: str | None = None) -> Doc:
        doc = {"created_at": now_iso(), **data}
        return self.set(collection, new_id(prefix or collection.rstrip("s")), doc)

    def create(self, collection: str, doc_id: str, data: Doc) -> Doc | None:
        from google.api_core.exceptions import AlreadyExists

        _check(collection)
        doc = {**data, "id": doc_id}
        try:
            self._db.collection(collection).document(doc_id).create(doc)
        except AlreadyExists:
            return None
        return doc

    def update_if(self, collection: str, doc_id: str, expect: Doc, data: Doc) -> Doc | None:
        from google.cloud import firestore

        _check(collection)
        ref = self._db.collection(collection).document(doc_id)

        @firestore.transactional
        def attempt(transaction) -> Doc | None:
            snap = ref.get(transaction=transaction)
            doc = snap.to_dict() if snap.exists else None
            if doc is None or any(doc.get(k) != v for k, v in expect.items()):
                return None
            transaction.update(ref, data)
            return {**doc, **data}

        return attempt(self._db.transaction())

    def query(
        self,
        collection: str,
        where: Iterable[Filter] = (),
        order_by: str | None = None,
        limit: int | None = None,
    ) -> list[Doc]:
        from google.cloud.firestore_v1 import Query
        from google.cloud.firestore_v1.base_query import FieldFilter

        _check(collection)
        q = self._db.collection(collection)
        for field, op, value in where:
            q = q.where(filter=FieldFilter(field, op, value))
        if order_by:
            desc = order_by.startswith("-")
            q = q.order_by(order_by.lstrip("-"), direction=Query.DESCENDING if desc else Query.ASCENDING)
        if limit:
            q = q.limit(limit)
        return [s.to_dict() for s in q.stream()]


def make_store(backend: str | None = None) -> Store:
    backend = backend or settings.db_backend
    if backend == "auto":
        backend = "firestore" if settings.firebase_project_id else "memory"
    if backend == "firestore":
        return FirestoreStore(settings.firebase_project_id)
    if backend == "memory":
        from app.seed_data import load_into

        store = MemoryStore()
        load_into(store)
        return store
    raise ValueError(f"DB_BACKEND must be auto, firestore or memory, not '{backend}'")


@lru_cache(maxsize=1)
def get_store() -> Store:
    """The process-wide store. Use as a FastAPI dependency: `store: Store = Depends(get_store)`."""
    return make_store()
