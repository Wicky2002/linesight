"""GET /dashboard/summary: one call for the manager dashboard (#23).

Per line, for one factory day:
- output: the hourly piece counts supervisors recorded that day (`output_source` "counter",
  plus `pieces_today` and `hours_counted`); with no counts, the approved line plan's rate
  (`output_source` "plan"). efficiency = total SMV / (workers × bottleneck load), from the plan.
- quality: that day's inline inspections (defect rate, most common defect and its step).
- final check: that day's measured batches.
Plus the number of approvals waiting for a person.

GET /dashboard/trends?days=&end=: the same numbers per day for charts, over the last `days`
days ending `end` (default today), with totals for that period and the one before it, and
defects by type and by step.
"""

from __future__ import annotations

from collections import Counter
from datetime import date as Date
from datetime import timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Query

from app.auth import AnyRole
from app.db import Doc, Store, factory_today, now_iso
from app.insights import output as output_mod
from app.routers import StoreDep
from app.seed_data import REAL_OUTPUT_SOURCE
from app.workflows.dry_run import line_stats

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


def _current_plan(store: Store, line_id: str, style_id: str | None) -> Doc | None:
    where = [("line_id", "==", line_id), ("status", "==", "approved")]
    if style_id:
        where.append(("style_id", "==", style_id))
    plans = store.query("line_plans", where=where)
    return max(plans, key=lambda p: p.get("decided_at") or p.get("created_at") or "", default=None)


def plan_output(plan: Doc, ops: dict[str, Doc]) -> dict[str, Any]:
    """Pieces an hour, efficiency and bottleneck for an approved plan."""
    loads = []
    for a in plan.get("assignments", []):
        smv = sum(ops[o]["smv"] for o in a.get("operation_ids", []) if o in ops)
        loads.append((smv / max(a.get("workers", 1), 1), a))
    if not loads:
        return {"pieces_per_hour": plan.get("pieces_per_hour"), "efficiency": None}
    worst_load, worst = max(loads, key=lambda x: x[0])
    workers = sum(max(a.get("workers", 1), 1) for _, a in loads)
    total_smv = sum(ops[o]["smv"] for _, a in loads for o in a.get("operation_ids", []) if o in ops)
    pph = plan.get("pieces_per_hour") or (60 / worst_load if worst_load else None)
    bottleneck = plan.get("bottleneck_operation_id")
    if not bottleneck and worst.get("operation_ids"):
        bottleneck = max(worst["operation_ids"], key=lambda o: ops.get(o, {}).get("smv", 0))
    return {
        "pieces_per_hour": round(float(pph), 1) if pph else None,
        "efficiency": round(total_smv / (workers * worst_load), 3) if worst_load else None,
        "bottleneck_operation_id": bottleneck,
    }


def summarize(store: Store, day: str) -> dict[str, Any]:
    inspections = store.query("inspections", where=[("date", "==", day)])
    batches = store.query("batches", where=[("date", "==", day)])
    ops_by_style: dict[str, dict[str, Doc]] = {}

    def ops_for(style_id: str | None) -> dict[str, Doc]:
        if style_id not in ops_by_style:
            found = store.query("operations", where=[("style_id", "==", style_id)]) if style_id else []
            ops_by_style[style_id] = {o["id"]: o for o in found}
        return ops_by_style[style_id]

    lines = []
    for line in sorted(store.query("lines"), key=lambda ln: ln["id"]):
        lid, style_id = line["id"], line.get("current_style_id")
        ops = ops_for(style_id)
        plan = _current_plan(store, lid, style_id)
        out = plan_output(plan, ops) if plan else {"pieces_per_hour": None, "efficiency": None}
        bottleneck = out.get("bottleneck_operation_id")
        pieces_today, hours_counted = output_mod.day_total(store, lid, day)
        counted = hours_counted > 0

        line_insp = [i for i in inspections if i.get("line_id") == lid]
        stats = line_stats(line_insp, [b for b in batches if b.get("line_id") == lid])
        top_op = Counter(
            d.get("likely_operation_id")
            for i in line_insp
            if i.get("result") == "fail"
            for d in i.get("defects", [])
            if d.get("type") == stats["top_defect"] and d.get("likely_operation_id")
        ).most_common(1)

        lines.append(
            {
                "line_id": lid,
                "name": line.get("name", lid),
                "style_id": style_id,
                "pieces_per_hour": round(pieces_today / hours_counted, 1) if counted else out["pieces_per_hour"],
                "planned_pieces_per_hour": out["pieces_per_hour"],
                "pieces_today": pieces_today if counted else None,
                "hours_counted": hours_counted,
                "target_per_hour": plan.get("target_per_hour") if plan else None,
                "efficiency": out["efficiency"],
                "output_source": "counter" if counted else ("plan" if plan else None),
                "line_plan_id": plan["id"] if plan else None,
                "bottleneck_operation_id": bottleneck,
                "bottleneck_operation": ops.get(bottleneck, {}).get("name") if bottleneck else None,
                **stats,
                "top_defect_operation": ops.get(top_op[0][0], {}).get("name") if top_op else None,
            }
        )

    return {
        "date": day,
        "updated_at": now_iso(),
        "pending_approvals": len(store.query("approvals", where=[("status", "==", "pending")])),
        "lines": lines,
    }


@router.get("/summary")
def dashboard_summary(
    store: StoreDep,
    user: AnyRole,
    date: Annotated[str | None, Query(pattern=r"^\d{4}-\d{2}-\d{2}$")] = None,
) -> dict[str, Any]:
    return summarize(store, date or factory_today())


MAX_TREND_DAYS = 90


def _period_totals(inspections: list[Doc], batches: list[Doc], outputs: list[Doc]) -> dict[str, Any]:
    stats = line_stats(inspections, batches)
    hours = len(outputs)
    pieces = sum(int(o["pieces"]) for o in outputs)
    return {
        "pieces": pieces,
        "per_hour": round(pieces / hours, 1) if hours else None,
        "inspections": stats["inspections"],
        "failed": stats["failed"],
        "defect_rate": stats["defect_rate"],
        "batches": stats["batches"],
        "batch_pass_rate": stats["batch_pass_rate"],
    }


def _line_totals(parts: tuple[list[Doc], list[Doc], list[Doc]], line_id: str) -> dict[str, Any]:
    ins, bat, out = ([x for x in part if x.get("line_id") == line_id] for part in parts)
    return _period_totals(ins, bat, out)


def _between(store: Store, collection: str, start: str, end: str) -> list[Doc]:
    return store.query(collection, where=[("date", ">=", start), ("date", "<=", end)])


def trends(store: Store, end: str, days: int = 30) -> dict[str, Any]:
    days = max(1, min(days, MAX_TREND_DAYS))
    last = Date.fromisoformat(end)
    first = last - timedelta(days=days - 1)
    prev_first = first - timedelta(days=days)
    dates = [(first + timedelta(days=i)).isoformat() for i in range(days)]
    lines = sorted(ln["id"] for ln in store.query("lines"))

    ins = _between(store, "inspections", prev_first.isoformat(), end)
    bat = _between(store, "batches", prev_first.isoformat(), end)
    out = _between(store, "output_logs", prev_first.isoformat(), end)
    start = first.isoformat()
    cur = (
        [i for i in ins if i["date"] >= start],
        [b for b in bat if b["date"] >= start],
        [o for o in out if o["date"] >= start],
    )
    prev = (
        [i for i in ins if i["date"] < start],
        [b for b in bat if b["date"] < start],
        [o for o in out if o["date"] < start],
    )

    series = []
    for d in dates:
        per_line = {}
        for lid in lines:
            day_ins = [i for i in cur[0] if i["date"] == d and i.get("line_id") == lid]
            day_bat = [b for b in cur[1] if b["date"] == d and b.get("line_id") == lid]
            day_out = [o for o in cur[2] if o["date"] == d and o.get("line_id") == lid]
            per_line[lid] = _period_totals(day_ins, day_bat, day_out)
        series.append({"date": d, "weekday": Date.fromisoformat(d).weekday(), "lines": per_line})

    failed = [i for i in cur[0] if i.get("result") == "fail"]
    by_type = Counter(d["type"] for i in failed for d in i.get("defects", []))
    by_op = Counter(i["likely_operation_id"] for i in failed if i.get("likely_operation_id"))
    ops = {o["id"]: o for o in store.query("operations")}
    targets = {}
    for ln in store.query("lines"):
        plan = _current_plan(store, ln["id"], ln.get("current_style_id"))
        targets[ln["id"]] = plan.get("target_per_hour") if plan else None

    return {
        "from": start,
        "to": end,
        "days": days,
        "lines": lines,
        "target_per_hour": targets,
        "sample_output": any(o.get("source") == REAL_OUTPUT_SOURCE for o in cur[2]),
        "series": series,
        "totals": {
            "current": _period_totals(*cur),
            "previous": _period_totals(*prev),
            "by_line": {lid: _line_totals(cur, lid) for lid in lines},
            "previous_by_line": {lid: _line_totals(prev, lid) for lid in lines},
        },
        "defects_by_type": [{"type": t, "count": n} for t, n in by_type.most_common()],
        "failures_by_operation": [
            {"operation_id": o, "name": ops.get(o, {}).get("name", o), "count": n} for o, n in by_op.most_common()
        ],
    }


@router.get("/trends")
def dashboard_trends(
    store: StoreDep,
    user: AnyRole,
    days: Annotated[int, Query(ge=1, le=MAX_TREND_DAYS)] = 30,
    end: Annotated[str | None, Query(pattern=r"^\d{4}-\d{2}-\d{2}$")] = None,
) -> dict[str, Any]:
    return trends(store, end or factory_today(), days)
