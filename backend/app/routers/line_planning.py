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

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from app.auth import AnyRole, Managers, User, require
from app.db import Doc
from app.line_planning.service import PlanError, PlanRequest, decide_plan, draft_plan
from app.routers import StoreDep

router = APIRouter(prefix="/line-plan", tags=["line planning"])

Planners = Annotated[User, Depends(require("engineer", "manager"))]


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
    req = PlanRequest(
        style_id=body.style_id,
        line_id=body.line_id,
        workers=body.workers,
        operations=[(o.id, o.smv) for o in body.operations],
        target_per_hour=body.target_per_hour,
        precedence=body.precedence,
    )
    try:
        return await run_in_threadpool(draft_plan, store, req, by=user.uid)
    except PlanError as exc:
        raise HTTPException(exc.status, detail={"message": str(exc)}) from exc


@router.get("/{plan_id}")
def get_line_plan(plan_id: str, store: StoreDep, user: AnyRole) -> Doc:
    doc = store.get("line_plans", plan_id)
    if not doc:
        raise HTTPException(404, detail={"message": f"Line plan {plan_id} not found"})
    return doc


@router.post("/{plan_id}/decision")
def decide_line_plan(plan_id: str, body: Decision, store: StoreDep, user: Managers) -> Doc:
    try:
        return decide_plan(store, plan_id, body.decision, by=user.uid, actor=user.actor, note=body.note)
    except PlanError as exc:
        raise HTTPException(exc.status, detail={"message": str(exc)}) from exc
