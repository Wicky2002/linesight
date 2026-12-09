"""Append-only audit log: every AI result, approval and agent action gets one entry.

Issue #17 builds the full log and its screen; modules call `record()` from day one so
nothing is missed.
"""

from __future__ import annotations

from typing import Any

from app.db import Doc, Store


def record(
    store: Store,
    *,
    actor: str,
    action: str,
    target: str,
    details: dict[str, Any] | None = None,
) -> Doc:
    """actor: user id, "ai:<module>" or "agent:<name>". action: dotted verb, e.g. "quality.check"."""
    return store.add(
        "audit_log",
        {"actor": actor, "action": action, "target": target, "details": details or {}},
        prefix="audit",
    )
