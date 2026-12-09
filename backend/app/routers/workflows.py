"""Workflow builder endpoints (issue #13).

POST /workflows/draft      plain-language request -> saved draft + readable summary
GET  /workflows            list workflows, newest first
GET  /workflows/{id}       one workflow
POST /workflows/{id}/test  dry run on a stored day (default: yesterday) -> what would have fired
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, ValidationError

from app import audit
from app.db import Store, factory_yesterday, now_iso
from app.gemini import GeminiError
from app.routers import StoreDep
from app.workflows import dry_run
from app.workflows.builder import WorkflowRejected, draft_workflow
from app.workflows.schema import Workflow

router = APIRouter(prefix="/workflows", tags=["workflows"])


class DraftRequest(BaseModel):
    request: str = Field(..., min_length=3, max_length=1000, examples=["If defects go above 3%, alert the supervisor"])
    # Until Firebase Auth lands (#12) the caller says who they are.
    created_by: str = "u-manager"


class TestRequest(BaseModel):
    date: str | None = Field(None, pattern=r"^\d{4}-\d{2}-\d{2}$", description="Day to replay; default yesterday")


@router.post("/draft")
def create_draft(body: DraftRequest, store: StoreDep) -> dict:
    try:
        draft = draft_workflow(body.request, store)
    except WorkflowRejected as exc:
        audit.record(
            store,
            actor="ai:workflow_builder",
            action="workflow.rejected",
            target="workflows",
            details={"request": body.request, "reason": str(exc), "unsupported": exc.unsupported},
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
            "created_by": body.created_by,
            "updated_at": now_iso(),
        },
        prefix="wf",
    )
    audit.record(
        store,
        actor="ai:workflow_builder",
        action="workflow.drafted",
        target=doc["id"],
        details={"request": body.request, "created_by": body.created_by},
    )
    return doc


@router.get("")
def list_workflows(store: StoreDep) -> list[dict]:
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
def get_workflow(workflow_id: str, store: StoreDep) -> dict:
    return _load(store, workflow_id)[0]


@router.post("/{workflow_id}/test")
def test_workflow(workflow_id: str, store: StoreDep, body: TestRequest | None = None) -> dict:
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
        },
        prefix="run",
    )
    audit.record(
        store,
        actor="agent:dry_run",
        action="workflow.tested",
        target=workflow_id,
        details={"run_id": run["id"], "date": day, "fired": len(result["fired"])},
    )
    return {"workflow_id": workflow_id, "run_id": run["id"], "summary_of_workflow": doc["summary"], **result}
