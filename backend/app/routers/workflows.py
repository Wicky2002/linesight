"""Workflow endpoints (issues #13, #14). Managers and admins only, except reading (supervisors too).

POST /workflows/draft          plain-language request -> saved draft + readable summary
GET  /workflows                list workflows, newest first
GET  /workflows/{id}           one workflow
POST /workflows/{id}/test      dry run on a stored day (default: yesterday): what would have fired
POST /workflows/{id}/replay    dry run on each of the last N days (default 30): how often it would fire
POST /workflows/{id}/activate  start listening for its trigger      /pause  stop
POST /workflows/{id}/run       run it for real now on a day (default: yesterday), via the agent
GET  /workflows/{id}/runs      its runs, newest first
POST /workflows/run-due        run the scheduled workflows whose time has come, then send queued
                               messages (#16). Cloud Scheduler calls it with X-Scheduler-Token.
"""

from __future__ import annotations

import secrets
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, HTTPException
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import BaseModel, Field, ValidationError

from app import audit, gemini, safety
from app.agents import runtime
from app.alerts.schedule import run_due
from app.auth import Managers, User, bearer_scheme, current_user, require
from app.config import settings
from app.db import Store, factory_yesterday, now_iso
from app.gemini import GeminiError
from app.routers import StoreDep
from app.workflows import dry_run
from app.workflows.builder import WorkflowRejected, draft_workflow
from app.workflows.schema import Workflow

router = APIRouter(prefix="/workflows", tags=["workflows"])
Readers = Annotated[User, Depends(require("manager", "supervisor"))]


class DraftRequest(BaseModel):
    request: str = Field(..., min_length=3, max_length=1000, examples=["If defects go above 3%, alert the supervisor"])
    language: Literal["en", "si", "ta"] = Field("en", description="Language of the draft's name and description")


class DayRequest(BaseModel):
    date: str | None = Field(None, pattern=r"^\d{4}-\d{2}-\d{2}$", description="Day to use; default yesterday")


class ReplayRequest(BaseModel):
    days: int = Field(30, ge=1, le=dry_run.MAX_REPLAY_DAYS)
    end: str | None = Field(None, pattern=r"^\d{4}-\d{2}-\d{2}$", description="Last day; default yesterday")


class RunRequest(DayRequest):
    engine: str | None = Field(None, pattern=r"^(adk|direct)$", description="Default: AGENT_ENGINE setting")


@router.post("/draft")
def create_draft(body: DraftRequest, store: StoreDep, user: Managers) -> dict:
    screen = safety.screen_prompt(body.request)
    if screen.blocked:
        audit.record(
            store,
            actor=f"safety:{screen.source}",
            action="workflow.blocked",
            target="workflows",
            details={"request": body.request, "reasons": screen.reasons, "note": screen.note},
            by=user.uid,
        )
        raise HTTPException(
            422,
            detail={
                "message": "This request looks like it is trying to change how LineSight's AI behaves, so it was "
                "not sent. Describe the rule you want, e.g. 'If defects go above 3%, alert the supervisor'.",
                "blocked": True,
                "screened_by": screen.source,
            },
        )
    try:
        draft = draft_workflow(body.request, store, body.language)
    except WorkflowRejected as exc:
        audit.record(
            store,
            actor="ai:workflow_builder",
            action="workflow.rejected",
            target="workflows",
            details={"request": body.request, "reason": str(exc), "unsupported": exc.unsupported},
            model=gemini.last_model_used or settings.gemini_model,
            by=user.uid,
        )
        raise HTTPException(422, detail={"message": str(exc), "unsupported": exc.unsupported}) from exc
    except GeminiError as exc:
        raise HTTPException(503, detail={"message": str(exc)}) from exc

    doc = store.add(
        "workflows",
        {
            "request": body.request,
            "workflow": draft.workflow.model_dump(),
            "summary": draft.summary,
            "warnings": draft.warnings,
            "status": "draft",
            "created_by": user.uid,
            "updated_at": now_iso(),
        },
        prefix="wf",
    )
    audit.record(
        store,
        actor="ai:workflow_builder",
        action="workflow.drafted",
        target=doc["id"],
        details={"request": body.request, "screened_by": screen.source},
        model=gemini.last_model_used or settings.gemini_model,
        by=user.uid,
    )
    return doc


def _scheduler_or_manager(
    store: StoreDep,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)] = None,
    x_dev_user: Annotated[str | None, Header(include_in_schema=False)] = None,
    x_scheduler_token: Annotated[str | None, Header(description="Cloud Scheduler: the SCHEDULER_TOKEN setting")] = None,
) -> str:
    """Cloud Scheduler (with the shared token) or a signed-in manager. Returns who called."""
    if x_scheduler_token is not None:
        if settings.scheduler_token and secrets.compare_digest(x_scheduler_token, settings.scheduler_token):
            return "scheduler"
        raise HTTPException(401, detail={"message": "Wrong X-Scheduler-Token"})
    return require("manager")(current_user(store, credentials, x_dev_user)).uid


@router.post("/run-due")
def run_due_now(store: StoreDep, caller: Annotated[str, Depends(_scheduler_or_manager)]) -> dict:
    """Run every scheduled workflow whose time has come today, then send queued messages."""
    result = run_due(store)
    if not result["anything_happened"]:
        return result  # called every minute: only real work goes in the audit log
    audit.record(
        store,
        actor="system:scheduler" if caller == "scheduler" else f"user:{caller}",
        action="workflow.run_due",
        target="workflows",
        details={
            "runs": result["runs"],
            "delivery": {k: v for k, v in result["delivery"].items() if k != "message_ids"},
        },
        by=None if caller == "scheduler" else caller,
    )
    return result


@router.get("")
def list_workflows(store: StoreDep, user: Readers) -> list[dict]:
    return store.query("workflows", order_by="-created_at", limit=100)


def _load(store: Store, workflow_id: str) -> tuple[dict, Workflow]:
    doc = store.get("workflows", workflow_id)
    if not doc:
        raise HTTPException(404, detail={"message": f"Workflow {workflow_id} not found"})
    try:
        return doc, Workflow.model_validate(doc["workflow"])
    except ValidationError as exc:
        raise HTTPException(409, detail={"message": "Stored workflow is no longer valid", "errors": str(exc)}) from exc


@router.get("/{workflow_id}")
def get_workflow(workflow_id: str, store: StoreDep, user: Readers) -> dict:
    return _load(store, workflow_id)[0]


@router.post("/{workflow_id}/replay")
def replay_workflow(workflow_id: str, store: StoreDep, user: Managers, body: ReplayRequest | None = None) -> dict:
    """Test a rule on history before switching it on. Reads only; nothing is sent or changed."""
    _, wf = _load(store, workflow_id)
    body = body or ReplayRequest()
    result = dry_run.replay(wf, store, body.days, body.end)
    audit.record(
        store,
        actor="agent:dry_run",
        action="workflow.replayed",
        target=workflow_id,
        details={"days": body.days, "from": result["from"], "to": result["to"], "fired": result["fired_total"]},
        by=user.uid,
    )
    return result


@router.post("/{workflow_id}/test")
def test_workflow(workflow_id: str, store: StoreDep, user: Managers, body: DayRequest | None = None) -> dict:
    doc, wf = _load(store, workflow_id)
    day = (body.date if body else None) or factory_yesterday()
    result = dry_run.run(wf, store, day)
    run = store.add(
        "workflow_runs",
        {
            "workflow_id": workflow_id,
            "mode": "dry_run",
            "date": day,
            "fired_count": len(result["fired"]),
            "result": result,
            "status": "done",
            "by": user.uid,
        },
        prefix="run",
    )
    audit.record(
        store,
        actor="agent:dry_run",
        action="workflow.tested",
        target=workflow_id,
        details={"run_id": run["id"], "date": day, "fired": len(result["fired"])},
        by=user.uid,
    )
    return {"workflow_id": workflow_id, "run_id": run["id"], "summary_of_workflow": doc["summary"], **result}


def _set_status(store: Store, workflow_id: str, status: str, user: User) -> dict:
    _load(store, workflow_id)
    changes = {"status": status, "updated_at": now_iso()}
    if status == "active":
        changes["activated_at"] = changes["updated_at"]  # a scheduled workflow's first run is after this
    doc = store.set("workflows", workflow_id, changes, merge=True)
    audit.record(store, actor=user.actor, action=f"workflow.{status}", target=workflow_id)
    return doc


@router.post("/{workflow_id}/activate")
def activate(workflow_id: str, store: StoreDep, user: Managers) -> dict:
    return _set_status(store, workflow_id, "active", user)


@router.post("/{workflow_id}/pause")
def pause(workflow_id: str, store: StoreDep, user: Managers) -> dict:
    return _set_status(store, workflow_id, "paused", user)


@router.post("/{workflow_id}/run")
def run_now(workflow_id: str, store: StoreDep, user: Managers, body: RunRequest | None = None) -> dict:
    """Run for real on a day's data: messages are queued, big actions become pending approvals."""
    _load(store, workflow_id)
    day = (body.date if body else None) or factory_yesterday()
    return runtime.run_workflow(store, workflow_id, day=day, by=user.uid, engine=body.engine if body else None)


@router.get("/{workflow_id}/runs")
def list_runs(workflow_id: str, store: StoreDep, user: Readers) -> list[dict]:
    runs = store.query("workflow_runs", where=[("workflow_id", "==", workflow_id)])
    runs.sort(key=lambda r: r.get("created_at", ""), reverse=True)
    return runs[:50]
