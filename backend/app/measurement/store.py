"""Persist measurement batches (in-memory now; Firestore when configured)."""

from __future__ import annotations

import threading
from copy import deepcopy
from datetime import UTC, datetime
from typing import Any

from app.config import settings

_lock = threading.Lock()
_batches: dict[str, dict[str, Any]] = {}


def _firestore_client():  # pragma: no cover - optional path
    if not settings.firebase_project_id:
        return None
    try:
        import firebase_admin
        from firebase_admin import credentials, firestore
    except ImportError:
        return None

    if not firebase_admin._apps:
        # Application Default Credentials / GOOGLE_APPLICATION_CREDENTIALS
        try:
            firebase_admin.initialize_app(options={"projectId": settings.firebase_project_id})
        except ValueError:
            # Already initialised elsewhere
            pass
        except Exception:
            try:
                firebase_admin.initialize_app(credentials.ApplicationDefault())
            except Exception:
                return None
    try:
        return firestore.client()
    except Exception:
        return None


def save_batch(batch: dict[str, Any]) -> dict[str, Any]:
    """Save a batch document; returns the stored record (with timestamps)."""
    record = deepcopy(batch)
    record["updated_at"] = datetime.now(UTC).isoformat()
    record.setdefault("created_at", record["updated_at"])

    with _lock:
        _batches[record["batch_id"]] = deepcopy(record)

    client = _firestore_client()
    if client is not None:  # pragma: no cover
        client.collection("batches").document(record["batch_id"]).set(record)

    return record


def get_batch(batch_id: str) -> dict[str, Any] | None:
    with _lock:
        local = _batches.get(batch_id)
        if local is not None:
            return deepcopy(local)

    client = _firestore_client()
    if client is not None:  # pragma: no cover
        snap = client.collection("batches").document(batch_id).get()
        if snap.exists:
            data = snap.to_dict() or {}
            with _lock:
                _batches[batch_id] = deepcopy(data)
            return data
    return None


def clear_batches() -> None:
    """Test helper: wipe the in-memory store."""
    with _lock:
        _batches.clear()
