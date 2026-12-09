"""Draft and decide line plans: shared by POST /line-plan and the rebalance_line workflow tool.

"Before" is the line's latest approved plan for the style when it still fits the request (same
operations, same head count); otherwise a simple split of the operations in order.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, field

from app import audit
from app.db import Doc, Store, factory_today, now_iso
from app.line_planning.balance import BalanceResult, LinePlanError, Operation, Plan, balance
from app.line_planning.explain import explain

SOLVER = "OR-Tools CP-SAT"


class PlanError(ValueError):
    """A request the planner can't use. `status` is the HTTP code the API answers with."""

    def __init__(self, message: str, status: int = 422) -> None:
        super().__init__(message)
        self.status = status


@dataclass
class PlanRequest:
    style_id: str
    line_id: str
    workers: int
    operations: Sequence[tuple[str, float]]  # (operation id, SMV in minutes)
    target_per_hour: int | None = None
    precedence: Sequence[tuple[str, str]] = field(default_factory=list)


def approved_plans(store: Store, line_id: str, style_id: str | None = None) -> list[Doc]:
    where = [("line_id", "==", line_id), ("status", "==", "approved")]
    if style_id:
        where.append(("style_id", "==", style_id))
    return store.query("line_plans", where=where)


def current_plan(store: Store, line_id: str, style_id: str | None = None) -> Doc | None:
    """The line's approved plan (latest decided), or None."""
    plans = approved_plans(store, line_id, style_id)
    return max(plans, key=lambda p: p.get("decided_at") or p.get("created_at") or "", default=None)


def _current_layout(store: Store, req: PlanRequest, op_ids: set[str]) -> list[dict] | None:
    latest = current_plan(store, req.line_id, req.style_id)
    if not latest:
        return None
    stations = latest.get("assignments") or []
    placed = sorted(o for s in stations for o in s.get("operation_ids", []))
    same_line = placed == sorted(op_ids) and sum(s.get("workers", 1) for s in stations) == req.workers
    return stations if same_line else None


def _balance(req: PlanRequest, operations: list[Operation], current: list[dict] | None) -> BalanceResult:
    def run(layout: list[dict] | None) -> BalanceResult:
        return balance(
            operations,
            req.workers,
            target_per_hour=req.target_per_hour,
            precedence=req.precedence,
            current=[s["operation_ids"] for s in layout] if layout else None,
            current_workers=[s.get("workers", 1) for s in layout] if layout else None,
        )

    if current:
        try:
            return run(current)
        except LinePlanError:
            pass  # today's layout breaks this request's rules (e.g. new precedence): compare with a simple split
    return run(None)


def _plan(plan: Plan) -> dict:
    return {
        "assignments": [
            {
                "station": s.station,
                "operation_ids": list(s.operation_ids),
                "workers": s.workers,
                "smv": s.smv,
                "load_min": s.load_min,
            }
            for s in plan.assignments
        ],
        "bottleneck_station": plan.bottleneck_station,
        "bottleneck_operation_id": plan.bottleneck_operation_id,
        "cycle_time_min": plan.cycle_time_min,
        "efficiency": plan.efficiency,
        "pieces_per_hour": plan.pieces_per_hour,
    }


def _result_fields(result: BalanceResult, operations: list[Operation]) -> dict:
    after = _plan(result.after)
    smv = {op.id: op.smv for op in operations}
    cycle = max(sum(smv[o] for o in s.operation_ids) / s.workers for s in result.after.assignments)
    return {
        "workers": result.workers,
        "total_smv": result.total_smv,
        "target_per_hour": result.target_per_hour,
        "before": _plan(result.before),
        "after": after,
        "before_source": result.before_source,
        "moved_operation_ids": list(result.moved_operation_ids),
        "meets_target": result.meets_target,
        "optimal": result.optimal,
        # Top-level copies of the new plan, as docs/data-model.md (line_plans) lists them.
        "assignments": after["assignments"],
        "bottleneck_operation_id": after["bottleneck_operation_id"],
        # Whole pieces the line finishes in an hour (59.6 is 59), so it agrees with meets_target.
        "pieces_per_hour": math.floor(60 / cycle + 1e-9),
    }


def draft_plan(
    store: Store, req: PlanRequest, *, by: str | None, actor: str = "ai:line_planning", extra: Doc | None = None
) -> Doc:
    """Balance the line, explain it, save it as a draft and audit it. Raises PlanError."""
    if not store.get("styles", req.style_id):
        raise PlanError(f"Style {req.style_id} not found", 404)
    if not store.get("lines", req.line_id):
        raise PlanError(f"Line {req.line_id} not found", 404)
    known = {o["id"]: o for o in store.query("operations", where=[("style_id", "==", req.style_id)])}
    unknown = [oid for oid, _ in req.operations if oid not in known]
    if unknown:
        raise PlanError(f"Style {req.style_id} has no operation {unknown}")
    operations = [
        Operation(
            id=oid,
            name=known[oid]["name"],
            smv=smv,  # as sent: the planner may be trying a new SMV
            sequence=known[oid].get("sequence", 0),
            machine=known[oid].get("machine"),
        )
        for oid, smv in req.operations
    ]
    current = _current_layout(store, req, {o.id for o in operations})
    try:
        result = _balance(req, operations, current)
    except LinePlanError as exc:
        raise PlanError(str(exc)) from exc
    explanation, model = explain(result, operations)

    doc = store.add(
        "line_plans",
        {
            "style_id": req.style_id,
            "line_id": req.line_id,
            "date": factory_today(),
            "by": by,
            "operations": [{"id": o.id, "name": o.name, "smv": o.smv, "machine": o.machine} for o in operations],
            **_result_fields(result, operations),
            "explanation": explanation,
            "model": model,
            "solver": SOLVER,
            "status": "draft",
            **(extra or {}),
        },
        prefix="lp",
    )
    audit.record(
        store,
        actor=actor,
        action="line_plan.drafted",
        target=doc["id"],
        details={
            "line_id": req.line_id,
            "workers": req.workers,
            "before_per_hour": result.before.pieces_per_hour,
            "after_per_hour": result.after.pieces_per_hour,
            "moved": list(result.moved_operation_ids),
        },
        model=model,
        by=by,
    )
    return doc


def decide_plan(store: Store, plan_id: str, decision: str, *, by: str, actor: str, note: str = "") -> Doc:
    """Approve or reject a draft. Approving replaces the line's previously approved plan for the style."""
    plan = store.get("line_plans", plan_id)
    if not plan:
        raise PlanError(f"Line plan {plan_id} not found", 404)
    if plan.get("status") != "draft":
        raise PlanError(f"This plan was already {plan.get('status')}", 409)
    status = "approved" if decision == "approve" else "rejected"
    if status == "approved":
        for old in approved_plans(store, plan["line_id"], plan["style_id"]):
            store.set("line_plans", old["id"], {"status": "replaced", "replaced_by": plan_id}, merge=True)
    doc = store.set(
        "line_plans",
        plan_id,
        {"status": status, "decided_by": by, "decided_at": now_iso(), "note": note},
        merge=True,
    )
    audit.record(
        store,
        actor=actor,
        action=f"line_plan.{status}",
        target=plan_id,
        details={"line_id": plan["line_id"], "note": note},
        by=by,
    )
    return doc
