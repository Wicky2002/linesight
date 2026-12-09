"""Line planning endpoints (issue #4).

POST /line-plan                  engineers, managers: {style_id, line_id, workers, operations: [{id, smv}],
                                 target_per_hour?, precedence?: [[before, after]]}
                                 -> OR-Tools plan, before vs after, bottleneck, efficiency and a
                                 plain-language explanation (#3), saved as a draft (line_plans).
GET  /line-plan/{id}             anyone with a role
POST /line-plan/{id}/decision    managers: {"decision": "approve" | "reject", "note": "..."}; approving
                                 marks the line's previously approved plan for the style "replaced"

"Before" is the line's latest approved plan for the style when it still fits the request (same
operations, same head count); otherwise a simple split of the operations in order.
"""

from __future__ import annotations

import math
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from app import audit
from app.auth import AnyRole, Managers, User, require
from app.db import Doc, Store, factory_today, now_iso
from app.line_planning.balance import BalanceResult, LinePlanError, Operation, Plan, balance
from app.line_planning.explain import explain
from app.routers import StoreDep

router = APIRouter(prefix="/line-plan", tags=["line planning"])

Planners = Annotated[User, Depends(require("engineer", "manager"))]
SOLVER = "OR-Tools CP-SAT"


class OperationIn(BaseModel):
    id: str = Field(min_length=1, max_length=40)
    smv: float = Field(gt=0, le=60, description="Standard minute value, minutes")


class LinePlanRequest(BaseModel):
    style_id: str
    line_id: str
    workers: int = Field(ge=1, le=200)
    operations: list[OperationIn] = Field(min_length=1, max_length=60)
    target_per_hour: int | None = Field(None, ge=1, le=10_000)
    precedence: list[tuple[str, str]] = Field(
        default_factory=list, description="[before, after] pairs: before is done at the same station or earlier"
    )


class Decision(BaseModel):
    decision: Literal["approve", "reject"]
    note: str = Field("", max_length=300)


@router.post("")
async def create_line_plan(body: LinePlanRequest, store: StoreDep, user: Planners) -> Doc:
    if not store.get("styles", body.style_id):
        raise HTTPException(404, detail={"message": f"Style {body.style_id} not found"})
    if not store.get("lines", body.line_id):
        raise HTTPException(404, detail={"message": f"Line {body.line_id} not found"})

    known = {o["id"]: o for o in store.query("operations", where=[("style_id", "==", body.style_id)])}
    unknown = [o.id for o in body.operations if o.id not in known]
    if unknown:
        raise HTTPException(422, detail={"message": f"Style {body.style_id} has no operation {unknown}"})
    operations = [
        Operation(
            id=o.id,
            name=known[o.id]["name"],
            smv=o.smv,  # as sent: the planner may be trying a new SMV
            sequence=known[o.id].get("sequence", 0),
            machine=known[o.id].get("machine"),
        )
        for o in body.operations
    ]
    current = _current_layout(store, body, {o.id for o in operations})
    try:
        result = await run_in_threadpool(_balance, body, operations, current)
    except LinePlanError as exc:
        raise HTTPException(422, detail={"message": str(exc)}) from exc
    explanation, model = await run_in_threadpool(explain, result, operations)

    doc = store.add(
        "line_plans",
        {
            "style_id": body.style_id,
            "line_id": body.line_id,
            "date": factory_today(),
            "by": user.uid,
            "operations": [{"id": o.id, "name": o.name, "smv": o.smv, "machine": o.machine} for o in operations],
            **_result_fields(result, operations),
            "explanation": explanation,
            "model": model,
            "solver": SOLVER,
            "status": "draft",
        },
        prefix="lp",
    )
    audit.record(
        store,
        actor="ai:line_planning",
        action="line_plan.drafted",
        target=doc["id"],
        details={
            "line_id": body.line_id,
            "workers": body.workers,
            "before_per_hour": result.before.pieces_per_hour,
            "after_per_hour": result.after.pieces_per_hour,
            "moved": list(result.moved_operation_ids),
        },
        model=model,
        by=user.uid,
    )
    return doc


@router.get("/{plan_id}")
def get_line_plan(plan_id: str, store: StoreDep, user: AnyRole) -> Doc:
    return _get(store, plan_id)


@router.post("/{plan_id}/decision")
def decide_line_plan(plan_id: str, body: Decision, store: StoreDep, user: Managers) -> Doc:
    plan = _get(store, plan_id)
    if plan.get("status") != "draft":
        raise HTTPException(409, detail={"message": f"This plan was already {plan.get('status')}"})
    status = "approved" if body.decision == "approve" else "rejected"
    if status == "approved":
        # One approved plan per line and style: it is the layout the next plan starts from.
        for old in _approved(store, plan["line_id"], plan["style_id"]):
            store.set("line_plans", old["id"], {"status": "replaced", "replaced_by": plan_id}, merge=True)
    doc = store.set(
        "line_plans",
        plan_id,
        {"status": status, "decided_by": user.uid, "decided_at": now_iso(), "note": body.note},
        merge=True,
    )
    audit.record(
        store,
        actor=user.actor,
        action=f"line_plan.{status}",
        target=plan_id,
        details={"line_id": plan["line_id"], "note": body.note},
        by=user.uid,
    )
    return doc


def _balance(body: LinePlanRequest, operations: list[Operation], current: list[dict] | None) -> BalanceResult:
    def run(layout: list[dict] | None) -> BalanceResult:
        return balance(
            operations,
            body.workers,
            target_per_hour=body.target_per_hour,
            precedence=body.precedence,
            current=[s["operation_ids"] for s in layout] if layout else None,
            current_workers=[s.get("workers", 1) for s in layout] if layout else None,
        )

    if current:
        try:
            return run(current)
        except LinePlanError:
            pass  # today's layout breaks this request's rules (e.g. new precedence): compare with a simple split
    return run(None)


def _current_layout(store: Store, body: LinePlanRequest, op_ids: set[str]) -> list[dict] | None:
    """The line's latest approved plan for this style, if it still describes the same line."""
    plans = _approved(store, body.line_id, body.style_id)
    if not plans:
        return None
    latest = max(plans, key=lambda p: p.get("decided_at") or p.get("created_at", ""))
    stations = latest.get("assignments") or []
    placed = sorted(o for s in stations for o in s.get("operation_ids", []))
    same_line = placed == sorted(op_ids) and sum(s.get("workers", 1) for s in stations) == body.workers
    return stations if same_line else None


def _approved(store: Store, line_id: str, style_id: str) -> list[Doc]:
    return store.query(
        "line_plans",
        where=[("line_id", "==", line_id), ("style_id", "==", style_id), ("status", "==", "approved")],
    )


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


def _get(store: Store, plan_id: str) -> Doc:
    doc = store.get("line_plans", plan_id)
    if not doc:
        raise HTTPException(404, detail={"message": f"Line plan {plan_id} not found"})
    return doc
