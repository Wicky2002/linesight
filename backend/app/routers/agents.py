"""Role helpers and their coordinator (issue #15).

POST /agents/events              route one event to its helper (see app/agents/coordinator.py)
POST /agents/demo                managers: plant a repeat defect and run the whole chain:
                                 defect -> ticket -> supervisor alert -> buyer-update draft
GET  /tickets                    maintenance tickets the inspector helper opened, newest first
POST /tickets/{id}/close         maintenance, supervisors, managers: the machine is fixed
GET  /buyer-updates              merchandisers, managers: buyer-update drafts, newest first
POST /buyer-updates/{id}/sent    merchandisers: "I checked and sent it myself"
"""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app import audit
from app.agents import coordinator
from app.auth import AnyRole, Managers, User, require
from app.db import factory_today, now_iso
from app.routers import StoreDep
from app.seed_data import STYLE_ID

router = APIRouter(tags=["role helpers"])

# Who may send each event (admin always may).
EVENT_ROLES = {
    "inspection.completed": {"inspector", "manager"},
    "line.output": {"supervisor", "manager"},
    "buyer_update": {"merchandiser", "manager"},
}
Senders = Annotated[User, Depends(require("inspector", "supervisor", "merchandiser", "manager"))]
Fixers = Annotated[User, Depends(require("maintenance", "supervisor", "manager"))]
Merchandisers = Annotated[User, Depends(require("merchandiser", "manager"))]

DEMO_LINE, DEMO_STEP, DEMO_PASSES = "L1", "op-02", 22


class Event(BaseModel):
    type: Literal["inspection.completed", "line.output", "buyer_update"]
    inspection_id: str | None = None
    line_id: str | None = None
    pieces: int | None = Field(None, ge=0, le=100_000)
    hours: float | None = Field(None, gt=0, le=24)
    style_id: str | None = None
    day: str | None = Field(None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    engine: Literal["adk", "direct"] | None = None


@router.post("/agents/events")
def send_event(body: Event, store: StoreDep, user: Senders) -> dict:
    if user.role != "admin" and user.role not in EVENT_ROLES[body.type]:
        raise HTTPException(403, detail={"message": f"{body.type} is for: {', '.join(sorted(EVENT_ROLES[body.type]))}"})
    if body.type == "line.output" and user.role == "supervisor" and body.line_id:
        line = store.get("lines", body.line_id) or {}
        if line.get("supervisor_id") != user.uid:
            raise HTTPException(
                403, detail={"message": f"You can report output only for your own line, not {body.line_id}"}
            )
    event = body.model_dump(exclude_none=True, exclude={"engine"})
    engine = body.engine if user.role in ("manager", "admin") else None  # only managers pick the engine
    result = coordinator.handle_event(store, event, by=user.uid, engine=engine)
    if result["status"] == "refused":
        raise HTTPException(422, detail={"message": result["reason"]})
    return result


class DemoRequest(BaseModel):
    engine: Literal["adk", "direct"] | None = None


@router.post("/agents/demo")
def run_demo(store: StoreDep, user: Managers, body: DemoRequest | None = None) -> dict:
    """Plant a morning of checks on Line 1 today, ending in two fails at Collar attach, and run every helper.

    Produces a maintenance ticket, a supervisor alert and a buyer-update draft, all in the
    audit log. Safe to run again: the ticket stays one, and nobody is told twice.
    """
    engine = body.engine if body else None
    day = factory_today()
    # A morning of inline checks on Line 1: 22 pieces pass, then two fail at the same step.
    for n in range(DEMO_PASSES):
        store.set(
            "inspections",
            f"in-demo-{day}-p{n:02d}",
            {
                "style_id": STYLE_ID,
                "line_id": DEMO_LINE,
                "date": day,
                "created_at": now_iso(),
                "result": "pass",
                "defects": [],
                "likely_operation_id": None,
                "confidence": 0.93,
                "check_by_hand": False,
                "inspector_id": user.uid,
                "source": "demo",
            },
        )
    steps = []
    for n in (1, 2):
        inspection_id = f"in-demo-{day}-{n}"
        store.set(
            "inspections",
            inspection_id,
            {
                "style_id": STYLE_ID,
                "line_id": DEMO_LINE,
                "date": day,
                "created_at": now_iso(),
                "result": "fail",
                "defects": [
                    {
                        "type": "skipped_stitches",
                        "description": "Skipped stitches along the collar seam (planted for the demo)",
                        "box_2d": [120, 380, 260, 620],
                        "severity": "major",
                        "likely_operation_id": DEMO_STEP,
                        "confidence": 0.9,
                    }
                ],
                "likely_operation_id": DEMO_STEP,
                "confidence": 0.9,
                "check_by_hand": False,
                "inspector_id": user.uid,
                "source": "demo",
            },
        )
        steps.append(
            coordinator.handle_event(
                store, {"type": "inspection.completed", "inspection_id": inspection_id}, by=user.uid, engine=engine
            )
        )
    steps.append(
        coordinator.handle_event(
            store, {"type": "buyer_update", "style_id": STYLE_ID, "day": day}, by=user.uid, engine=engine
        )
    )
    ticket_id = next((s["result"].get("ticket_id") for s in steps if s["result"].get("ticket_id")), None)
    messages = [store.get("messages", m) for s in steps for m in s["message_ids"]]
    audit.record(store, actor=user.actor, action="agents.demo", target=ticket_id or "none", details={"day": day})
    return {
        "ticket": store.get("tickets", ticket_id) if ticket_id else None,
        "messages": [m for m in messages if m],
        "buyer_update": store.get("buyer_updates", f"bu-{STYLE_ID}-{day}"),
        "steps": steps,
    }


@router.get("/tickets")
def list_tickets(store: StoreDep, user: AnyRole, status: str | None = "open") -> list[dict]:
    docs = store.query("tickets", where=[("status", "==", status)] if status else [])
    return sorted(docs, key=lambda d: d.get("created_at", ""), reverse=True)[:100]


class CloseTicket(BaseModel):
    note: str | None = Field(None, max_length=500)


@router.post("/tickets/{ticket_id}/close")
def close_ticket(ticket_id: str, store: StoreDep, user: Fixers, body: CloseTicket | None = None) -> dict:
    ticket = store.get("tickets", ticket_id)
    if not ticket:
        raise HTTPException(404, detail={"message": f"Ticket {ticket_id} not found"})
    if ticket["status"] != "open":
        raise HTTPException(409, detail={"message": f"Ticket {ticket_id} is already {ticket['status']}"})
    doc = store.update_if(
        "tickets",
        ticket_id,
        {"status": "open"},
        {"status": "closed", "closed_by": user.uid, "closed_at": now_iso(), "note": body.note if body else None},
    )
    if not doc:
        raise HTTPException(409, detail={"message": f"Ticket {ticket_id} was just closed by someone else"})
    audit.record(store, actor=user.actor, action="ticket.closed", target=ticket_id, details={"note": doc.get("note")})
    return doc


@router.get("/buyer-updates")
def list_buyer_updates(store: StoreDep, user: Merchandisers) -> list[dict]:
    docs = store.query("buyer_updates")
    return sorted(docs, key=lambda d: d.get("updated_at", ""), reverse=True)[:50]


@router.post("/buyer-updates/{update_id}/sent")
def mark_sent(update_id: str, store: StoreDep, user: Merchandisers) -> dict:
    """The merchandiser checked the draft and sent it from their own mailbox."""
    doc = store.update_if(
        "buyer_updates", update_id, {"status": "draft"}, {"status": "sent", "sent_by": user.uid, "sent_at": now_iso()}
    )
    if not doc:
        exists = store.get("buyer_updates", update_id)
        raise HTTPException(
            409 if exists else 404,
            detail={"message": f"Buyer update {update_id} " + ("was already marked sent" if exists else "not found")},
        )
    audit.record(store, actor=user.actor, action="buyer_update.sent", target=update_id)
    return doc
