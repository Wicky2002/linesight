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
    return {}  # move_workers: the line plan applies it


@router.post("/{approval_id}/decide")
def decide(approval_id: str, body: Decision, store: StoreDep, user: Managers) -> dict:
    ap = store.get("approvals", approval_id)
    if not ap:
        raise HTTPException(404, detail={"message": f"Approval {approval_id} not found"})
    if ap.get("status") != "pending":
        raise HTTPException(409, detail={"message": f"Already {ap.get('status')} by {ap.get('decided_by')}"})

    outcome = _carry_out(store, ap, user.uid) if body.decision == "approve" else {}
    status = "approved" if body.decision == "approve" else "rejected"
    updated = store.set(
        "approvals",
        approval_id,
        {"status": status, "decided_by": user.uid, "decided_at": now_iso(), "note": body.note, "outcome": outcome},
        merge=True,
    )
    audit.record(
        store,
        actor=user.actor,
        action=f"approval.{status}",
        target=approval_id,
        details={"kind": ap["kind"], "target": ap["target"], "note": body.note, "outcome": outcome},
    )

    # The run is finished once nothing it asked for is still pending.
    run_id = ap.get("workflow_run_id")
    if run_id:
        pending = [a for a in store.query("approvals", where=[("workflow_run_id", "==", run_id)])]
        if all(a.get("status") != "pending" for a in pending):
            store.set("workflow_runs", run_id, {"status": "done", "finished_at": now_iso()}, merge=True)
    return updated
