"""Production data the manager's workflows reason over.

POST /output                     supervisors, managers: pieces a line finished in one hour
                                 {line_id, hour, pieces, date?}; recording an hour again replaces it.
                                 Runs the output.logged workflows.
GET  /output?date=&line_id=      anyone with a role: hourly counts and the last hour against target
GET  /orders                     anyone with a role: open orders
POST /orders                     merchandisers, managers: {id, style_id, buyer, quantity, due_date, line_ids, ...}
GET  /orders/forecast?date=      anyone with a role: finish date and risk for every open order
GET  /insights/causes?line_id=&date=&operation_id=
                                 managers, supervisors, engineers: why a step makes defects
GET  /lines                      anyone with a role
PUT  /lines/{id}/style           managers, engineers: {style_id}; the line starts a new style.
                                 Runs the style.started workflows.
GET  /time-study-tasks?status=   anyone with a role
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app import audit
from app.agents import runtime
from app.auth import AnyRole, User, require
from app.db import Doc, factory_today, factory_yesterday, now_iso
from app.insights import output as output_mod
from app.insights import shipment
from app.insights.causes import find_causes
from app.routers import StoreDep

router = APIRouter(tags=["production"])
DateQ = Annotated[str | None, Query(pattern=r"^\d{4}-\d{2}-\d{2}$")]
Counters = Annotated[User, Depends(require("supervisor", "manager"))]
OrderEditors = Annotated[User, Depends(require("merchandiser", "manager"))]
Investigators = Annotated[User, Depends(require("manager", "supervisor", "engineer"))]
StyleSetters = Annotated[User, Depends(require("manager", "engineer"))]


class OutputIn(BaseModel):
    line_id: str
    hour: int = Field(..., ge=output_mod.FIRST_HOUR, le=output_mod.LAST_HOUR, description="8 = 08:00-08:59")
    pieces: int = Field(..., ge=0, le=5000)
    date: str | None = Field(None, pattern=r"^\d{4}-\d{2}-\d{2}$", description="Default: today")


@router.post("/output")
def record_output(body: OutputIn, store: StoreDep, user: Counters, background: BackgroundTasks) -> Doc:
    if not store.get("lines", body.line_id):
        raise HTTPException(404, detail={"message": f"Line {body.line_id} not found"})
    own_line = (store.get("users", user.uid) or {}).get("line_id")
    if user.role == "supervisor" and own_line and own_line != body.line_id:
        raise HTTPException(403, detail={"message": f"You supervise {own_line}, not {body.line_id}"})
    day = body.date or factory_today()
    doc = output_mod.record_output(store, body.line_id, day, body.hour, body.pieces, user.uid)
    audit.record(
        store,
        actor=user.actor,
        action="output.recorded",
        target=doc["id"],
        details={"line_id": body.line_id, "date": day, "hour": body.hour, "pieces": body.pieces},
        by=user.uid,
    )
    background.add_task(runtime.trigger_event, store, "output.logged", doc["id"], user.uid, day)
    return {**doc, "vs_target": output_mod.output_vs_target(store, body.line_id, day, 1, end_hour=body.hour)}


@router.get("/output")
def list_output(store: StoreDep, user: AnyRole, date: DateQ = None, line_id: str | None = None) -> list[dict]:
    day = date or factory_today()
    lines = [line_id] if line_id else sorted(ln["id"] for ln in store.query("lines"))
    out = []
    for lid in lines:
        counts = output_mod.hourly(store, lid, day)
        out.append(
            {
                "line_id": lid,
                "date": day,
                "hours": [{"hour": h, "pieces": counts[h]} for h in sorted(counts)],
                "total": sum(counts.values()),
                "last_hour": output_mod.output_vs_target(store, lid, day, 1, counts=counts),
            }
        )
    return out


class OrderIn(BaseModel):
    id: str = Field(..., min_length=1, max_length=40, pattern=r"^[A-Za-z0-9_-]+$")
    style_id: str
    buyer: str = Field("", max_length=80)
    quantity: int = Field(..., ge=1, le=10_000_000)
    due_date: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$")
    start_date: str | None = Field(None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    line_ids: list[str] = Field(..., min_length=1)
    good_pieces_before: int = Field(0, ge=0, description="Good pieces finished before LineSight counted")


@router.get("/orders")
def list_orders(store: StoreDep, user: AnyRole) -> list[Doc]:
    return sorted(store.query("orders"), key=lambda o: o.get("due_date", ""))


@router.post("/orders")
def save_order(body: OrderIn, store: StoreDep, user: OrderEditors) -> Doc:
    if not store.get("styles", body.style_id):
        raise HTTPException(404, detail={"message": f"Style {body.style_id} not found"})
    unknown = [lid for lid in body.line_ids if not store.get("lines", lid)]
    if unknown:
        raise HTTPException(404, detail={"message": f"No line {unknown}"})
    data = body.model_dump()
    data.update(start_date=body.start_date or factory_today(), status="open", updated_at=now_iso(), by=user.uid)
    doc = store.set("orders", body.id, data)
    audit.record(store, actor=user.actor, action="order.saved", target=body.id, details=data, by=user.uid)
    return doc


@router.get("/orders/forecast")
def order_forecast(store: StoreDep, user: AnyRole, date: DateQ = None) -> list[dict]:
    return shipment.all_forecasts(store, date or factory_today())


@router.get("/insights/causes")
def causes(
    store: StoreDep, user: Investigators, line_id: str, date: DateQ = None, operation_id: str | None = None
) -> dict:
    if not store.get("lines", line_id):
        raise HTTPException(404, detail={"message": f"Line {line_id} not found"})
    if operation_id and not store.get("operations", operation_id):
        raise HTTPException(404, detail={"message": f"Operation {operation_id} not found"})
    return find_causes(store, line_id, date or factory_yesterday(), operation_id)


@router.get("/lines")
def list_lines(store: StoreDep, user: AnyRole) -> list[Doc]:
    return sorted(store.query("lines"), key=lambda ln: ln["id"])


class StyleIn(BaseModel):
    style_id: str


@router.put("/lines/{line_id}/style")
def start_style(line_id: str, body: StyleIn, store: StoreDep, user: StyleSetters, background: BackgroundTasks) -> Doc:
    line = store.get("lines", line_id)
    if not line:
        raise HTTPException(404, detail={"message": f"Line {line_id} not found"})
    if not store.get("styles", body.style_id):
        raise HTTPException(404, detail={"message": f"Style {body.style_id} not found"})
    previous = line.get("current_style_id")
    if previous == body.style_id:
        raise HTTPException(409, detail={"message": f"{line_id} is already on {body.style_id}"})
    store.set("lines", line_id, {"current_style_id": body.style_id}, merge=True)
    change = store.add(
        "style_changes",
        {
            "line_id": line_id,
            "style_id": body.style_id,
            "previous_style_id": previous,
            "date": factory_today(),
            "by": user.uid,
            "created_at": now_iso(),
        },
        prefix="sc",
    )
    audit.record(
        store,
        actor=user.actor,
        action="line.style_started",
        target=line_id,
        details={"style_id": body.style_id, "previous_style_id": previous, "change_id": change["id"]},
        by=user.uid,
    )
    background.add_task(runtime.trigger_event, store, "style.started", change["id"], user.uid)
    return {**(store.get("lines", line_id) or {}), "change": change}


@router.get("/time-study-tasks")
def list_tasks(store: StoreDep, user: AnyRole, status: str | None = "open") -> list[Doc]:
    tasks = store.query("time_study_tasks", where=[("status", "==", status)] if status else ())
    return sorted(tasks, key=lambda t: (t.get("due_date", ""), t.get("line_id", ""), t.get("operation_id", "")))
