"""Dry run: replay one day of stored data through a workflow and say what would have fired.

Nothing is sent or changed. Rules:
- Scheduled workflows run once, at their time on the day after `day`, and look at `day`.
  With no conditions they fire once for the factory; with conditions they are checked per line.
- inspection.completed replays that day's inspections in time order and fires when the
  line's running defect rate first crosses the condition (and again only after it drops back).
- batch.measured checks each batch measured that day on its own.
"""

from __future__ import annotations

import operator
from collections import Counter
from datetime import date, timedelta
from typing import Any

from app.db import Doc, Store
from app.workflows.schema import TOOLS, Condition, Workflow

_CMP = {">": operator.gt, ">=": operator.ge, "<": operator.lt, "<=": operator.le, "==": operator.eq, "!=": operator.ne}
_WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


def _rate(failed: int, total: int) -> float | None:
    return round(100 * failed / total, 1) if total else None


def line_stats(inspections: list[Doc], batches: list[Doc]) -> dict[str, Any]:
    judged = [i for i in inspections if i.get("result") in ("pass", "fail")]
    failed = [i for i in judged if i["result"] == "fail"]
    measured = sum(b.get("pieces_measured", 0) for b in batches)
    passed = sum(b.get("pieces_passed", 0) for b in batches)
    top = Counter(d["type"] for i in failed for d in i.get("defects", [])).most_common(1)
    return {
        "inspections": len(judged),
        "failed": len(failed),
        "defect_rate": _rate(len(failed), len(judged)),
        "batches": len(batches),
        "batches_failed": [b["id"] for b in batches if b.get("status") == "fail"],
        "batch_pass_rate": round(100 * passed / measured, 1) if measured else None,
        "top_defect": top[0][0] if top else None,
    }


def _holds(c: Condition, metrics: dict[str, Any]) -> bool:
    if c.metric == "batch_status":
        statuses = metrics.get("batch_statuses", [])
        return any(_CMP[c.op](s, c.status) for s in statuses)
    v = metrics.get(c.metric)
    return v is not None and _CMP[c.op](v, c.value)


def _all_hold(wf: Workflow, metrics: dict[str, Any], line_id: str | None) -> bool:
    conds = [c for c in wf.conditions if not c.line_id or c.line_id == line_id]
    if not conds:
        return False
    results = [_holds(c, metrics) for c in conds]
    return all(results) if wf.match == "all" else any(results)


def _reason(wf: Workflow, metrics: dict[str, Any]) -> str:
    parts = []
    for c in wf.conditions:
        if c.metric == "batch_status":
            parts.append(f"batch result {', '.join(metrics.get('batch_statuses', [])) or '-'}")
        else:
            v = metrics.get(c.metric)
            parts.append(f"{c.metric.replace('_', ' ')} {v}% ({c.op} {c.value:g}%)")
    return "; ".join(parts)


def _recipient(store: Store, role: str | None, line_id: str | None) -> str:
    if not role:
        return ""
    if role == "supervisor" and line_id:
        line = store.get("lines", line_id) or {}
        user = store.get("users", line.get("supervisor_id", "")) if line.get("supervisor_id") else None
        if user:
            return f"{user['name']} (supervisor, {line_id})"
    users = store.query("users", where=[("role", "==", role)], limit=1)
    return f"{users[0]['name']} ({role})" if users else role


def _preview_actions(
    wf: Workflow, store: Store, line_id: str | None, context: dict[str, Any], report: dict | None
) -> list[dict[str, Any]]:
    out = []
    for a in wf.actions:
        to = _recipient(store, a.to_role, line_id)
        if a.tool == "send_report":
            text = "Daily report: " + "; ".join(
                f"{lid}: defect rate {s['defect_rate']}%, batches failed {len(s['batches_failed'])}/{s['batches']}"
                for lid, s in (report or {}).items()
            )
        elif a.tool == "hold_batch":
            text = f"Hold batch {context.get('batch_id', '?')}"
        elif a.tool == "create_ticket":
            text = f"Ticket: check the machine at {context.get('operation_id') or 'the likely step'} on {line_id}"
        else:
            text = a.message or context.get("reason", "")
        out.append(
            {
                "tool": a.tool,
                "to": to,
                "channel": a.channel,
                "preview": text,
                "needs_approval": TOOLS[a.tool]["big"],
            }
        )
    return out


def run(wf: Workflow, store: Store, day: str) -> dict[str, Any]:
    inspections = sorted(store.query("inspections", where=[("date", "==", day)]), key=lambda d: d["created_at"])
    batches = sorted(store.query("batches", where=[("date", "==", day)]), key=lambda d: d["created_at"])
    line_ids = sorted({d["line_id"] for d in inspections + batches} | {ln["id"] for ln in store.query("lines")})

    fired: list[dict[str, Any]] = []
    t = wf.trigger
    report = {
        lid: line_stats([i for i in inspections if i["line_id"] == lid], [b for b in batches if b["line_id"] == lid])
        for lid in line_ids
    }

    if t.type == "schedule":
        run_day = date.fromisoformat(day) + timedelta(days=1)
        at = f"{run_day.isoformat()}T{t.time}"
        evaluated = 1
        if _WEEKDAYS[run_day.weekday()] not in t.days:
            note = f"Would not run: {run_day.strftime('%A')} is not one of its days."
        elif not wf.conditions:
            fired.append(
                {
                    "at": at,
                    "line_id": None,
                    "reason": "scheduled",
                    "context": {"reason": "scheduled"},
                    "actions": _preview_actions(wf, store, None, {}, report),
                }
            )
            note = ""
        else:
            for lid in line_ids:
                metrics = {
                    **report[lid],
                    "batch_statuses": [b["status"] for b in batches if b["line_id"] == lid],
                }
                if _all_hold(wf, metrics, lid):
                    reason = _reason(wf, metrics)
                    fired.append(
                        {
                            "at": at,
                            "line_id": lid,
                            "reason": reason,
                            "context": {"reason": reason},
                            "actions": _preview_actions(wf, store, lid, {"reason": reason}, report),
                        }
                    )
            note = ""
    elif t.event == "inspection.completed":
        evaluated = len(inspections)
        running: dict[str, list[Doc]] = {lid: [] for lid in line_ids}
        active: dict[str, bool] = dict.fromkeys(line_ids, False)
        for ins in inspections:
            lid = ins["line_id"]
            running.setdefault(lid, []).append(ins)
            metrics = line_stats(running[lid], [])
            now = _all_hold(wf, metrics, lid)
            if now and not active.get(lid):
                reason = _reason(wf, metrics) + f" after {metrics['inspections']} inspections"
                ctx = {"reason": reason, "operation_id": ins.get("likely_operation_id")}
                fired.append(
                    {
                        "at": ins["created_at"],
                        "line_id": lid,
                        "reason": reason,
                        "trigger_id": ins["id"],
                        "context": ctx,
                        "actions": _preview_actions(wf, store, lid, ctx, report),
                    }
                )
            active[lid] = now
        note = ""
    else:  # batch.measured
        evaluated = len(batches)
        for b in batches:
            metrics = {"batch_pass_rate": round(100 * b["pass_rate"], 1), "batch_statuses": [b["status"]]}
            if _all_hold(wf, metrics, b["line_id"]):
                reason = f"batch {b['id']}: " + _reason(wf, metrics)
                fired.append(
                    {
                        "at": b["created_at"],
                        "line_id": b["line_id"],
                        "reason": reason,
                        "trigger_id": b["id"],
                        "context": {"reason": reason, "batch_id": b["id"]},
                        "actions": _preview_actions(
                            wf, store, b["line_id"], {"reason": reason, "batch_id": b["id"]}, report
                        ),
                    }
                )
        note = ""

    if not inspections and not batches:
        note = (note + " " if note else "") + f"No inspections or batches stored for {day}; re-run the seed script."
    n = len(fired)
    summary = (
        note
        or (f"Would have fired {n} time{'s' if n != 1 else ''} on {day}." if n else f"Would not have fired on {day}.")
    ).strip()
    return {"date": day, "events_checked": evaluated, "fired": fired, "summary": summary, "report": report}
