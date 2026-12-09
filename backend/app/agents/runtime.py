"""Run a saved workflow for real (issue #14).

1. Decide what fires with the same rules as the dry run (app/workflows/dry_run.py).
2. Check the run limit (max runs per workflow per day).
3. Carry out each fired item's actions with the four guarded tools:
   - engine "adk": a Google ADK agent calls the tools and writes the messages in plain words;
     afterwards the plain executor fills in anything it skipped (tool writes are idempotent,
     so nothing is sent twice). If the agent fails, the plain executor does everything.
   - engine "direct": the plain executor only (no LLM).
4. Save a workflow_runs document and audit it.

Run status: done | waiting_approval | stopped_limit | blocked_limit | nothing_fired | failed.
"""

from __future__ import annotations

import logging
from typing import Any

from app import audit
from app.agents.tools import ACTOR, ToolBox
from app.config import settings
from app.db import Doc, Store, factory_today, new_id, now_iso
from app.workflows import dry_run
from app.workflows.schema import Workflow

log = logging.getLogger(__name__)


def _runs_today(store: Store, workflow_id: str) -> int:
    today = factory_today()
    runs = store.query("workflow_runs", where=[("workflow_id", "==", workflow_id)])
    return sum(1 for r in runs if r.get("mode") == "live" and r.get("run_date") == today and r.get("fired_count"))


def _alert_text(wf: Workflow, item: dict[str, Any], line_name: str | None, custom: str | None) -> str:
    where = f"{line_name}: " if line_name else ""
    return (custom or f"{where}{item['reason']}.") + f" (workflow: {wf.name})"


def execute_direct(box: ToolBox, wf: Workflow, fired: list[dict[str, Any]], day: str) -> None:
    """Carry out every planned action in order. Safe to call after the ADK agent (idempotent)."""
    names = {ln["id"]: ln["name"] for ln in box.store.query("lines")}
    for item in fired:
        line_id = item.get("line_id")
        ctx = item.get("context") or {}
        for a in wf.actions:
            if box.stopped:
                return
            if a.tool == "send_report":
                report = box.make_report(day)
                box.send_alert(a.to_role, report["text"], None, a.channel or "email")
            elif a.tool == "send_alert":
                box.send_alert(
                    a.to_role, _alert_text(wf, item, names.get(line_id), a.message), line_id, a.channel or "chat"
                )
            elif a.tool == "create_ticket":
                step = ctx.get("operation_id") or "the step that caused the defects"
                where = names.get(line_id, line_id)
                text = f"Maintenance ticket: check the machine at {step} on {where}. {item['reason']}."
                box.send_alert("maintenance", text, line_id, "chat")
            elif a.tool == "hold_batch":
                batch = ctx.get("batch_id") or item.get("trigger_id")
                box.request_approval("hold_batch", batch, f"Hold batch {batch}: {item['reason']}.")
            elif a.tool == "find_cause":
                box.find_cause(line_id, day, a.to_role or "supervisor", ctx.get("operation_id"), a.channel or "chat")
            elif a.tool == "rebalance_line":
                if line_id:
                    box.rebalance_line(line_id, item["reason"])
            elif a.tool == "check_shipments":
                box.check_shipments(day, a.to_role or "merchandiser", a.channel or "email")
            elif a.tool == "schedule_time_studies":
                if line_id and ctx.get("style_id"):
                    box.schedule_time_studies(ctx["style_id"], line_id, day, a.days or 2, a.to_role or "engineer")
            elif a.tool == "send_email":
                target = ctx.get("batch_id") or item.get("trigger_id") or line_id or "factory"
                body = a.message or f"{item['reason']}."
                box.request_approval(
                    "send_email",
                    target,
                    f"Email the {a.to_role} about {target}: {body}",
                    {"to_role": a.to_role, "message": body, "line_id": line_id},
                )


def run_workflow(
    store: Store,
    workflow_id: str,
    *,
    day: str | None = None,
    trigger_id: str | None = None,
    by: str | None = None,
    engine: str | None = None,
) -> Doc:
    """Run one workflow on `day` (default today). With trigger_id, act only on that event."""
    doc = store.get("workflows", workflow_id)
    if not doc:
        raise KeyError(workflow_id)
    wf = Workflow.model_validate(doc["workflow"])
    day = day or factory_today()
    engine = (engine or settings.agent_engine).lower()

    plan = dry_run.run(wf, store, day)
    fired = plan["fired"]
    if trigger_id:
        fired = [f for f in fired if f.get("trigger_id") == trigger_id]

    run: Doc = {
        "workflow_id": workflow_id,
        "mode": "live",
        "engine": engine,
        "date": day,
        "run_date": factory_today(),
        "trigger_id": trigger_id,
        "fired_count": len(fired),
        "fired": [{k: f.get(k) for k in ("at", "line_id", "reason", "trigger_id")} for f in fired],
        "by": by,
        "created_at": now_iso(),
    }
    run_id = new_id("run")

    if not fired:
        run.update(status="nothing_fired", summary=plan["summary"])
        if trigger_id:  # event checks happen on every inspection; don't store the no-ops
            return {**run, "id": None}
        return store.set("workflow_runs", run_id, run)

    if _runs_today(store, workflow_id) >= settings.max_runs_per_day:
        reason = f"run limit reached ({settings.max_runs_per_day} runs per day)"
        run.update(status="blocked_limit", summary=reason)
        saved = store.set("workflow_runs", run_id, run)
        audit.record(
            store,
            actor=ACTOR,
            action="workflow.limit_reached",
            target=run_id,
            details={"workflow_id": workflow_id, "limit": "runs_per_day", "max": settings.max_runs_per_day},
            by=by,
        )
        return saved

    box = ToolBox(
        store,
        workflow_id=workflow_id,
        workflow=wf,
        run_id=run_id,
        max_messages=settings.max_messages_per_run,
        by=by,
        day=day,
        fired=fired,
    )
    error = None
    if engine == "adk":
        try:
            from app.agents.adk_agent import run_with_adk

            run_with_adk(box, wf, fired, day)
        except Exception as exc:  # LLM down, quota, bad tool call... the plain executor covers it
            error = f"ADK agent failed, used the plain executor: {exc}"[:300]
            log.warning(error)
    execute_direct(box, wf, fired, day)

    if box.stopped:
        status = "stopped_limit"
    elif box.approval_ids:
        status = "waiting_approval"
    else:
        status = "done"
    run.update(
        status=status,
        messages_sent=box.messages_sent,
        message_ids=box.message_ids,
        approval_ids=box.approval_ids,
        tool_calls=box.calls,
        stopped_reason=box.stopped,
        engine_error=error,
        summary=_summary(box, len(fired)),
    )
    saved = store.set("workflow_runs", run_id, run)
    audit.record(
        store,
        actor=ACTOR,
        action="workflow.run",
        target=run_id,
        details={"workflow_id": workflow_id, "status": status, "fired": len(fired), "engine": engine},
        model=settings.gemini_model if engine == "adk" and not error else None,
        by=by,
    )
    return saved


def _summary(box: ToolBox, fired: int) -> str:
    parts = [f"Fired {fired} time{'s' if fired != 1 else ''}", f"{box.messages_sent} message(s) queued"]
    if box.approval_ids:
        parts.append(f"{len(box.approval_ids)} approval(s) waiting")
    if box.already_done:
        parts.append(f"{box.already_done} already done by an earlier run (not repeated)")
    if box.stopped:
        parts.append(f"stopped: {box.stopped}")
    return ", ".join(parts) + "."


def trigger_event(store: Store, event: str, target_id: str, by: str | None = None, day: str | None = None) -> list[Doc]:
    """Call after saving an inspection ("inspection.completed") or a batch ("batch.measured").

    Runs every ACTIVE workflow listening for that event. Never raises: a broken workflow
    must not break the shop-floor request that triggered it.
    """
    results = []
    for doc in store.query("workflows", where=[("status", "==", "active")]):
        if (doc.get("workflow") or {}).get("trigger", {}).get("event") != event:
            continue
        try:
            results.append(run_workflow(store, doc["id"], day=day, trigger_id=target_id, by=by))
        except Exception as exc:
            log.exception("workflow %s failed on %s %s", doc["id"], event, target_id)
            audit.record(
                store,
                actor=ACTOR,
                action="workflow.failed",
                target=doc["id"],
                details={"event": event, "target": target_id, "error": str(exc)[:300]},
                by=by,
            )
    return results
