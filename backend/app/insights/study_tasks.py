"""Time studies to do when a line starts a new style.

One task per (style, line, step), due a few working days after the start. A step with a
time study on that line in the last 30 days needs none. A saved time study closes its task.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from app.db import Doc, Store, now_iso
from app.insights import add_working_days

RECENT_DAYS = 30


def task_id(style_id: str, line_id: str, operation_id: str) -> str:
    return f"tst-{style_id}-{line_id}-{operation_id}"


def _recent_study(store: Store, style_id: str, line_id: str, operation_id: str, day: str) -> Doc | None:
    oldest = (date.fromisoformat(day) - timedelta(days=RECENT_DAYS)).isoformat()
    for s in store.query("time_studies", where=[("operation_id", "==", operation_id)]):
        if s.get("style_id") == style_id and s.get("line_id") == line_id and oldest <= (s.get("date") or "") <= day:
            return s
    return None


def plan_tasks(store: Store, style_id: str, line_id: str, day: str, within_days: int = 2) -> list[dict[str, Any]]:
    """What would be scheduled (no writes): steps without a recent study and without a task."""
    due = add_working_days(date.fromisoformat(day), within_days).isoformat()
    out = []
    ops = sorted(store.query("operations", where=[("style_id", "==", style_id)]), key=lambda o: o.get("sequence", 0))
    for op in ops:
        tid = task_id(style_id, line_id, op["id"])
        existing = store.get("time_study_tasks", tid)
        if existing and existing.get("status") == "open":
            continue
        if _recent_study(store, style_id, line_id, op["id"], day):
            continue
        out.append({"id": tid, "operation_id": op["id"], "operation": op.get("name"), "due_date": due})
    return out


def schedule(
    store: Store,
    style_id: str,
    line_id: str,
    day: str,
    within_days: int = 2,
    *,
    by: str | None = None,
    workflow_id: str | None = None,
) -> list[Doc]:
    created = []
    for t in plan_tasks(store, style_id, line_id, day, within_days):
        doc = store.set(
            "time_study_tasks",
            t["id"],
            {
                "style_id": style_id,
                "line_id": line_id,
                "operation_id": t["operation_id"],
                "operation": t["operation"],
                "date": day,
                "due_date": t["due_date"],
                "status": "open",
                "assigned_role": "engineer",
                "workflow_id": workflow_id,
                "by": by,
                "created_at": now_iso(),
            },
        )
        created.append(doc)
    return created


def close_for_study(store: Store, study: Doc) -> Doc | None:
    """A time study was saved: close its task, if there is one."""
    if not (study.get("style_id") and study.get("line_id") and study.get("operation_id")):
        return None
    tid = task_id(study["style_id"], study["line_id"], study["operation_id"])
    task = store.get("time_study_tasks", tid)
    if not task or task.get("status") != "open":
        return None
    return store.set(
        "time_study_tasks", tid, {"status": "done", "time_study_id": study.get("id"), "done_at": now_iso()}, merge=True
    )
