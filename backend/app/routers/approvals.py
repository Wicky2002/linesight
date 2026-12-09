"""Approvals: big actions wait here until a manager decides (issues #14, #22).

GET  /approvals?status=pending       anyone with a role
POST /approvals/{id}/decide          managers and admins: {"decision": "approve" | "reject", "note": "..."}

Approving carries out the held action: hold_batch marks the batch "hold"; send_email
queues the email (status "queued", delivered by the alerts module, #16).
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app import audit
from app.auth import AnyRole, Managers
from app.db import Store, now_iso
from app.line_planning.service import PlanError, decide_plan
from app.routers import StoreDep

router = APIRouter(prefix="/approvals", tags=["approvals"])


class Decision(BaseModel):
    decision: Literal["approve", "reject"]
    note: str = Field("", max_length=300)


@router.get("")
def list_approvals(store: StoreDep, user: AnyRole, status: str | None = "pending") -> list[dict]:
    docs = store.query("approvals", where=[("status", "==", status)] if status else [])
    docs.sort(key=lambda d: d.get("created_at", ""), reverse=True)
    return docs


def _carry_out(store: Store, ap: dict, by: str) -> dict:
    kind, target = ap["kind"], ap["target"]
    if kind == "hold_batch":
        if not store.get("batches", target):
            raise HTTPException(409, detail={"message": f"Batch {target} no longer exists"})
        store.set("batches", target, {"ship_decision": "hold", "held_by": by, "held_at": now_iso()}, merge=True)
        return {"batch": target, "ship_decision": "hold"}
    if kind == "send_email":
        details = ap.get("details") or {}
        role = details.get("to_role", "merchandiser")
        users = store.query("users", where=[("role", "==", role)])
        ids = []
        for u in users:
            msg = store.add(
                "messages",
                {
                    "run_id": ap.get("workflow_run_id"),
                    "workflow_id": ap.get("workflow_id"),
                    "approval_id": ap["id"],
                    "to_user_id": u["id"],
                    "to_name": u.get("name"),
                    "to_role": role,
                    "line_id": details.get("line_id"),
                    "channel": "email",
                    "body": details.get("message") or ap.get("summary", ""),
                    "status": "queued",
                },
                prefix="msg",
            )
            ids.append(msg["id"])
        return {"emails_queued": len(ids), "message_ids": ids}
    if kind == "line_plan":
        plan_id = (ap.get("details") or {}).get("line_plan_id")
        if not plan_id:
            raise HTTPException(409, detail={"message": "This approval has no line plan attached"})
        try:
            plan = decide_plan(store, plan_id, "approve", by=by, actor="approval", note=f"approval {ap['id']}")
        except PlanError as exc:
            raise HTTPException(exc.status, detail={"message": str(exc)}) from exc
        return {"line_plan_id": plan_id, "status": plan["status"]}
    return {}  # move_workers: the line plan applies it


@router.post("/{approval_id}/decide")
def decide(approval_id: str, body: Decision, store: StoreDep, user: Managers) -> dict:
    status = "approved" if body.decision == "approve" else "rejected"
    # Claim it atomically (a Firestore transaction): of two clicks at once, only one gets past
    # here, so the action is carried out once.
    claimed = store.update_if(
        "approvals",
        approval_id,
        {"status": "pending"},
        {"status": "deciding", "decided_by": user.uid, "decided_at": now_iso()},
    )
    if not claimed:
        ap = store.get("approvals", approval_id)
        if not ap:
            raise HTTPException(404, detail={"message": f"Approval {approval_id} not found"})
        raise HTTPException(409, detail={"message": f"Already {ap.get('status')} by {ap.get('decided_by')}"})

    try:
        outcome = _carry_out(store, claimed, user.uid) if status == "approved" else _reject(store, claimed, user.uid)
    except Exception:
        # Could not carry it out: give it back so a manager can try again or reject it.
        store.set("approvals", approval_id, {"status": "pending", "decided_by": None, "decided_at": None}, merge=True)
        raise
    updated = store.set(
        "approvals",
        approval_id,
        {"status": status, "note": body.note, "outcome": outcome},
        merge=True,
    )
    audit.record(
        store,
        actor=user.actor,
        action=f"approval.{status}",
        target=approval_id,
        details={"kind": claimed["kind"], "target": claimed["target"], "note": body.note, "outcome": outcome},
    )
    _finish_runs(store, claimed)
    return updated


def _reject(store: Store, ap: dict, by: str) -> dict:
    """Rejecting a line-plan approval rejects its draft too, so it isn't left waiting."""
    plan_id = (ap.get("details") or {}).get("line_plan_id") if ap.get("kind") == "line_plan" else None
    if plan_id and (store.get("line_plans", plan_id) or {}).get("status") == "draft":
        decide_plan(store, plan_id, "reject", by=by, actor="approval", note=f"approval {ap['id']}")
        return {"line_plan_id": plan_id, "status": "rejected"}
    return {}


def _finish_runs(store: Store, ap: dict) -> None:
    """A run is finished once nothing it asked for is still pending.

    A re-run can wait on an approval an earlier run created, so check every waiting run of
    the workflow that lists this approval, not only the run that created it.
    """
    if not ap.get("workflow_id"):
        return
    runs = store.query("workflow_runs", where=[("workflow_id", "==", ap["workflow_id"])])
    for run in runs:
        ids = run.get("approval_ids") or []
        if run.get("status") != "waiting_approval" or ap["id"] not in ids:
            continue
        statuses = [(store.get("approvals", a) or {}).get("status") for a in ids]
        if all(s not in ("pending", "deciding") for s in statuses):
            store.set("workflow_runs", run["id"], {"status": "done", "finished_at": now_iso()}, merge=True)
