"""Append-only audit log (issue #17): every AI result, approval and agent action, with who and when.

    from app import audit
    audit.record(store, actor=user.actor, action="time_study.analyzed", target=doc["id"],
                 details={"cycles": 12}, model=settings.gemini_model, confidence=0.91)

actor:  "user:<uid>" for people, "ai:<module>" for a model call, "agent:<name>" for the workflow agent.
action: dotted verb, e.g. "quality.check", "workflow.run", "tool.send_alert", "approval.approved".
by:     the signed-in person who caused it, when the actor is an AI or agent.
Entries are never updated or deleted.
"""

from __future__ import annotations

from typing import Any

from app.db import Doc, Store, factory_today


def record(
    store: Store,
    *,
    actor: str,
    action: str,
    target: str,
    details: dict[str, Any] | None = None,
    model: str | None = None,
    confidence: float | None = None,
    by: str | None = None,
) -> Doc:
    return store.add(
        "audit_log",
        {
            "actor": actor,
            "action": action,
            "target": target,
            "details": details or {},
            "model": model,
            "confidence": confidence,
            "by": by,
            "date": factory_today(),
        },
        prefix="audit",
    )


# Name used in the issue.
log = record
