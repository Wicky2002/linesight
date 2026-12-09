"""Dry run: replay one day of stored data through a workflow and say what would have fired.

Nothing is sent or changed. Rules:
- Scheduled workflows run once, at their time on the day after `day`, and look at `day`.
  With no conditions they fire once for the factory; with conditions they are checked per line.
- inspection.completed replays that day's inspections in time order and fires when the
  line's running defect rate first crosses the condition (and again only after it drops back).
  A defect_rate condition with `hours` looks only at the line's inspections in the last N hours.
  repeat_defect counts the line's last failed pieces in a row that share a defect type and a
  likely step (passed pieces in between do not break the run: a worn needle misses now and then).
- batch.measured checks each batch measured that day on its own.
- output.logged replays the day's hourly counts per line and fires when the average over the
  condition's hours first drops past it (and again only after it recovers).
- style.started fires once for each line that started a style that day.
A workflow with no conditions fires on an event only when its tools filter for themselves
(find_cause, check_shipments, schedule_time_studies), and find_cause only on failed pieces.

replay() runs the dry run over many days, so a manager sees how often a rule would have fired.
"""

from __future__ import annotations

import operator
from collections import Counter
from datetime import date, datetime, timedelta
from typing import Any

from app.db import Doc, Store, factory_yesterday
from app.insights import output as output_mod
from app.insights import shipment, study_tasks
from app.insights.causes import find_causes
from app.workflows.schema import SELF_FILTERING, TOOLS, Condition, Workflow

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


def _key(c: Condition) -> str:
    if c.metric == "output_vs_target":
        return f"output_vs_target:{c.hours or 1}"
    if c.metric == "defect_rate" and c.hours:
        return f"defect_rate:{c.hours}"
    return c.metric


def repeat_run(failed_in_order: list[Doc]) -> dict[str, Any]:
    """How many of the latest failed pieces in a row share a defect type and a likely step."""
    if not failed_in_order:
        return {"count": 0, "defect": None, "operation_id": None}
    last = failed_in_order[-1]
    op = last.get("likely_operation_id")
    best = {"count": 0, "defect": None, "operation_id": op}
    for kind in {d["type"] for d in last.get("defects", [])}:
        n = 0
        for ins in reversed(failed_in_order):
            if ins.get("likely_operation_id") != op or kind not in {d["type"] for d in ins.get("defects", [])}:
                break
            n += 1
        if n > best["count"]:
            best = {"count": n, "defect": kind, "operation_id": op}
    return best


def _window_rates(wf: Workflow, inspections: list[Doc], until: str | None = None) -> dict[str, Any]:
    """defect_rate over the last N hours (N from the workflow's conditions), ending at `until` or the last one."""
    out: dict[str, Any] = {}
    hours_used = {c.hours for c in wf.conditions if c.metric == "defect_rate" and c.hours}
    if not hours_used or not inspections:
        return out
    end = datetime.fromisoformat(until or inspections[-1]["created_at"])
    for h in hours_used:
        start = end - timedelta(hours=h)
        recent = [i for i in inspections if start < datetime.fromisoformat(i["created_at"]) <= end]
        stats = line_stats(recent, [])
        out[f"defect_rate:{h}"] = stats["defect_rate"]
        out[f"inspections:{h}"] = stats["inspections"]
    return out


def _holds(c: Condition, metrics: dict[str, Any]) -> bool:
    if c.metric == "batch_status":
        statuses = metrics.get("batch_statuses", [])
        return any(_CMP[c.op](s, c.status) for s in statuses)
    key = _key(c)
    v = metrics.get(key)
    return v is not None and _CMP[c.op](v, c.value)


def _all_hold(wf: Workflow, metrics: dict[str, Any], line_id: str | None) -> bool:
    conds = [c for c in wf.conditions if not c.line_id or c.line_id == line_id]
    if not conds:
        # No conditions: only tools that pick for themselves may run on every event.
        return not wf.conditions and any(a.tool in SELF_FILTERING for a in wf.actions)
    results = [_holds(c, metrics) for c in conds]
    return all(results) if wf.match == "all" else any(results)


def _reason(wf: Workflow, metrics: dict[str, Any]) -> str:
    parts = []
    for c in wf.conditions:
        if c.metric == "batch_status":
            parts.append(f"batch result {', '.join(metrics.get('batch_statuses', [])) or '-'}")
        elif c.metric == "output_vs_target":
            v = metrics.get(f"output_vs_target:{c.hours or 1}")
            per = metrics.get(f"per_hour:{c.hours or 1}")
            parts.append(
                f"output {per} pieces/hour over the last {c.hours or 1} h = {v}% of target ({c.op} {c.value:g}%)"
            )
        elif c.metric == "repeat_defect":
            v = metrics.get("repeat_defect")
            what = (metrics.get("repeat_kind") or "defect").replace("_", " ")
            at = metrics.get("repeat_operation_id") or "an unknown step"
            parts.append(f"{v} failed pieces in a row with {what} from {at} ({c.op} {c.value:g})")
        elif c.metric == "defect_rate" and c.hours:
            v = metrics.get(_key(c))
            n = metrics.get(f"inspections:{c.hours}")
            parts.append(f"defect rate {v}% over the last {c.hours} h ({n} pieces) ({c.op} {c.value:g}%)")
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
        elif a.tool == "find_cause":
            lines = [line_id] if line_id else [lid for lid, s in (report or {}).items() if s.get("failed")]
            found = [find_causes(store, lid, context.get("day") or "", context.get("operation_id")) for lid in lines]
            text = " ".join(f["summary"] for f in found) or "No failed pieces to explain."
        elif a.tool == "rebalance_line":
            text = f"Draft a new line plan for {line_id} with measured SMVs; a manager approves it first"
        elif a.tool == "check_shipments":
            risky = [f for f in shipment.all_forecasts(store, context.get("day") or "") if f["risk"] != "on_track"]
            text = (
                " ".join(f"Order {f['order_id']} is {f['risk'].replace('_', ' ')}: {f['why']}" for f in risky)
                or "All open orders are on track: no message."
            )
        elif a.tool == "schedule_time_studies":
            style, lid = context.get("style_id"), line_id
            todo = study_tasks.plan_tasks(store, style, lid, context.get("day") or "", a.days or 2) if style else []
            text = (
                f"{len(todo)} time study task(s) for {style} on {lid}, due {todo[0]['due_date']}: "
                + ", ".join(t["operation"] for t in todo)
                if todo
                else "Every step already has a recent time study or a task."
            )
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
                    "actions": _preview_actions(wf, store, None, {**{}, "day": day}, report),
                }
            )
            note = ""
        else:
            for lid in line_ids:
                line_ins = [i for i in inspections if i["line_id"] == lid]
                run_ = repeat_run([i for i in line_ins if i.get("result") == "fail"])
                metrics = {
                    **report[lid],
                    "batch_statuses": [b["status"] for b in batches if b["line_id"] == lid],
                    **_output_metrics(wf, store, lid, day),
                    **_window_rates(wf, line_ins, f"{day}T23:59:59"),
                    "repeat_defect": run_["count"],
                    "repeat_kind": run_["defect"],
                    "repeat_operation_id": run_["operation_id"],
                }
                if _all_hold(wf, metrics, lid):
                    reason = _reason(wf, metrics)
                    fired.append(
                        {
                            "at": at,
                            "line_id": lid,
                            "reason": reason,
                            "context": {"reason": reason},
                            "actions": _preview_actions(wf, store, lid, {**{"reason": reason}, "day": day}, report),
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
            run_ = repeat_run([i for i in running[lid] if i.get("result") == "fail"])
            metrics = {
                **line_stats(running[lid], []),
                **_window_rates(wf, running[lid]),
                # A passed piece leaves the run as it is, so it neither fires nor resets the rule.
                "repeat_defect": run_["count"],
                "repeat_kind": run_["defect"],
                "repeat_operation_id": run_["operation_id"],
            }
            now = _all_hold(wf, metrics, lid)
            if not wf.conditions:  # self-filtering tools: every failed piece, never a passed one
                now = now and ins.get("result") == "fail"
                active[lid] = False
            if now and not active.get(lid):
                reason = (
                    _reason(wf, metrics) + f" after {metrics['inspections']} inspections"
                    if wf.conditions
                    else f"failed piece {ins['id']} at {ins.get('likely_operation_id') or 'an unknown step'}"
                )
                ctx = {"reason": reason, "operation_id": ins.get("likely_operation_id")}
                fired.append(
                    {
                        "at": ins["created_at"],
                        "line_id": lid,
                        "reason": reason,
                        "trigger_id": ins["id"],
                        "context": ctx,
                        "actions": _preview_actions(wf, store, lid, {**ctx, "day": day}, report),
                    }
                )
            active[lid] = now
        note = ""
    elif t.event == "output.logged":
        logs = sorted(store.query("output_logs", where=[("date", "==", day)]), key=lambda d: (d["line_id"], d["hour"]))
        evaluated = len(logs)
        seen: dict[str, dict[int, int]] = {}
        active = {}
        for log in logs:
            lid = log["line_id"]
            seen.setdefault(lid, {})[int(log["hour"])] = int(log["pieces"])
            metrics = _output_metrics(wf, store, lid, day, end_hour=int(log["hour"]), counts=seen[lid])
            now = _all_hold(wf, metrics, lid)
            if now and not active.get(lid):
                reason = _reason(wf, metrics) + f" at {int(log['hour']):02d}:00"
                ctx = {"reason": reason}
                fired.append(
                    {
                        "at": log.get("updated_at") or log.get("created_at"),
                        "line_id": lid,
                        "reason": reason,
                        "trigger_id": log["id"],
                        "context": ctx,
                        "actions": _preview_actions(wf, store, lid, {**ctx, "day": day}, report),
                    }
                )
            active[lid] = now
        note = "" if logs else f"No hourly output recorded for {day}."
    elif t.event == "style.started":
        changes = sorted(store.query("style_changes", where=[("date", "==", day)]), key=lambda d: d["created_at"])
        evaluated = len(changes)
        for ch in changes:
            reason = f"{ch['line_id']} started style {ch['style_id']}"
            ctx = {"reason": reason, "style_id": ch["style_id"]}
            if _all_hold(wf, {}, ch["line_id"]) or not wf.conditions:
                fired.append(
                    {
                        "at": ch["created_at"],
                        "line_id": ch["line_id"],
                        "reason": reason,
                        "trigger_id": ch["id"],
                        "context": ctx,
                        "actions": _preview_actions(wf, store, ch["line_id"], {**ctx, "day": day}, report),
                    }
                )
        note = "" if changes else f"No line started a new style on {day}."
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
                            wf, store, b["line_id"], {**{"reason": reason, "batch_id": b["id"]}, "day": day}, report
                        ),
                    }
                )
        note = ""

    if not inspections and not batches and t.event not in ("output.logged", "style.started"):
        note = (note + " " if note else "") + f"No inspections or batches stored for {day}; re-run the seed script."
    n = len(fired)
    summary = (
        note
        or (f"Would have fired {n} time{'s' if n != 1 else ''} on {day}." if n else f"Would not have fired on {day}.")
    ).strip()
    return {"date": day, "events_checked": evaluated, "fired": fired, "summary": summary, "report": report}


def _output_metrics(
    wf: Workflow, store: Store, line_id: str, day: str, end_hour: int | None = None, counts: dict | None = None
) -> dict[str, Any]:
    """output_vs_target for each window length the workflow's conditions use."""
    out: dict[str, Any] = {}
    for hours in {c.hours or 1 for c in wf.conditions if c.metric == "output_vs_target"}:
        r = output_mod.output_vs_target(store, line_id, day, hours, end_hour=end_hour, counts=counts)
        out[f"output_vs_target:{hours}"] = r["pct_of_target"]
        out[f"per_hour:{hours}"] = r["per_hour"]
    return out


MAX_REPLAY_DAYS = 90


def replay(wf: Workflow, store: Store, days: int = 30, end: str | None = None) -> dict[str, Any]:
    """The dry run on each of the last `days` days (ending `end`, default yesterday): how often it would fire."""
    days = max(1, min(days, MAX_REPLAY_DAYS))
    last = date.fromisoformat(end or factory_yesterday())
    by_day = []
    total = 0
    with_data = 0
    for i in range(days - 1, -1, -1):
        d = (last - timedelta(days=i)).isoformat()
        r = run(wf, store, d)
        n = len(r["fired"])
        total += n
        has_data = r["events_checked"] > 0 or any(
            s.get("inspections") or s.get("batches") for s in r["report"].values()
        )
        with_data += has_data
        by_day.append(
            {
                "date": d,
                "fired": n,
                "had_data": bool(has_data),
                "items": [{k: f.get(k) for k in ("at", "line_id", "reason")} for f in r["fired"][:5]],
                "example_actions": r["fired"][0]["actions"] if r["fired"] else [],
            }
        )
    days_fired = sum(1 for b in by_day if b["fired"])
    first = by_day[0]["date"]
    summary = (
        f"Over {days} days ({first} to {last.isoformat()}), it would have fired {total} "
        f"time{'s' if total != 1 else ''} on {days_fired} day{'s' if days_fired != 1 else ''}"
        + (f" ({with_data} day{'s' if with_data != 1 else ''} had data)." if with_data < days else ".")
    )
    busiest = max(by_day, key=lambda b: b["fired"])
    if busiest["fired"]:
        summary += f" Busiest day: {busiest['date']} ({busiest['fired']})."
    return {
        "from": first,
        "to": last.isoformat(),
        "days": days,
        "fired_total": total,
        "days_fired": days_fired,
        "days_with_data": with_data,
        "by_day": by_day,
        "summary": summary,
    }
