"""GET /dashboard/summary: one call for the manager dashboard (#23).

Per line, for one factory day:
- output: the hourly piece counts supervisors recorded that day (`output_source` "counter",
  plus `pieces_today` and `hours_counted`); with no counts, the approved line plan's rate
  (`output_source` "plan"). efficiency = total SMV / (workers × bottleneck load), from the plan.
- quality: that day's inline inspections (defect rate, most common defect and its step).
- final check: that day's measured batches.
Plus the number of approvals waiting for a person.
"""

from __future__ import annotations

from collections import Counter
from typing import Annotated, Any

from fastapi import APIRouter, Query

from app.auth import AnyRole
from app.db import Doc, Store, factory_today, now_iso
from app.insights import output as output_mod
from app.routers import StoreDep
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
