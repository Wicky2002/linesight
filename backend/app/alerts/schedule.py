"""Timed workflows (issue #16): run each active scheduled workflow once a day, at its time.

run_due() is called by POST /workflows/run-due (Cloud Scheduler, every few minutes) or by
the in-process loop in app/main.py (SCHEDULER_INTERVAL_S). It is safe to call as often as
you like:

- A workflow is due when today is one of its days, its time (factory local) has passed,
  it has not run for today's slot yet, and it was switched on before that time. A run
  missed while the server was down is made up later the same day, never on another day.
- The slot is claimed on the workflow with an atomic update before it runs, so two checks
  at the same time (or a crash) can't run it twice. If the run raises, it is tried again on
  later checks, MAX_TRIES times in all.
- A scheduled workflow looks at yesterday's data (the same rule as the dry run), so a
  07:00 report covers the previous working day.

Then every queued message is sent (app/alerts/deliver.py).
"""

from __future__ import annotations

import logging
from datetime import date, datetime, timedelta
from typing import Any

from app import audit
from app.agents import runtime
from app.alerts.deliver import Channels, deliver_queued
from app.db import FACTORY_TZ, Doc, Store
from app.workflows.schema import DAYS, Workflow

log = logging.getLogger(__name__)
ACTOR = "system:scheduler"
MAX_TRIES = 3


def _slot(wf: Workflow, today: date) -> datetime:
    hour, minute = map(int, wf.trigger.time.split(":"))
    return datetime(today.year, today.month, today.day, hour, minute, tzinfo=FACTORY_TZ)


def _switched_on_at(doc: Doc) -> datetime | None:
    raw = doc.get("activated_at") or doc.get("updated_at")
    try:
        return datetime.fromisoformat(raw) if raw else None
    except ValueError:
        return None


def due_workflows(store: Store, now: datetime) -> list[tuple[Doc, str]]:
    """(workflow doc, slot id) for every scheduled workflow that should run now."""
    now = now.astimezone(FACTORY_TZ)
    today = now.date()
    due = []
    for doc in store.query("workflows", where=[("status", "==", "active")]):
        try:
            wf = Workflow.model_validate(doc["workflow"])
        except Exception:  # an old, no longer valid workflow; /workflows/{id} reports it
            continue
        if wf.trigger.type != "schedule" or DAYS[today.weekday()] not in wf.trigger.days:
            continue
        slot = _slot(wf, today)
        slot_id = slot.isoformat(timespec="minutes")
        switched_on = _switched_on_at(doc)
        if slot > now or doc.get("last_scheduled_slot") == slot_id:
            continue
        if doc.get("failed_slot") == slot_id and int(doc.get("failed_tries") or 0) >= MAX_TRIES:
            continue  # gave up on today's run; the audit log has why
        if switched_on and switched_on > slot:
            continue  # switched on after today's time: the first run is tomorrow
        due.append((doc, slot_id))
    return due


def run_due(store: Store, now: datetime | None = None, channels: Channels | None = None) -> dict[str, Any]:
    now = now or datetime.now(FACTORY_TZ)
    runs = []
    for doc, slot_id in due_workflows(store, now):
        previous = doc.get("last_scheduled_slot")
        if not store.update_if(
            "workflows", doc["id"], {"last_scheduled_slot": previous}, {"last_scheduled_slot": slot_id}
        ):
            continue  # another check claimed this run
        day = (date.fromisoformat(slot_id[:10]) - timedelta(days=1)).isoformat()
        try:
            run = runtime.run_workflow(store, doc["id"], day=day)
            runs.append({"workflow_id": doc["id"], "slot": slot_id, "run_id": run.get("id"), "status": run["status"]})
        except Exception as exc:  # one broken workflow must not stop the others
            log.exception("scheduled workflow %s failed", doc["id"])
            tries = int(doc.get("failed_tries") or 0) + 1 if doc.get("failed_slot") == slot_id else 1
            # Give the slot back so a later check tries again (up to MAX_TRIES).
            store.set(
                "workflows",
                doc["id"],
                {"last_scheduled_slot": previous, "failed_slot": slot_id, "failed_tries": tries},
                merge=True,
            )
            audit.record(
                store,
                actor=ACTOR,
                action="workflow.failed",
                target=doc["id"],
                details={"slot": slot_id, "try": tries, "error": str(exc)[:300]},
            )
            runs.append({"workflow_id": doc["id"], "slot": slot_id, "run_id": None, "status": "failed"})
    delivery = deliver_queued(store, channels)
    return {
        "checked_at": now.isoformat(timespec="seconds"),
        "runs": runs,
        "delivery": delivery.as_dict(),
        "anything_happened": bool(runs) or delivery.anything_happened,
    }
