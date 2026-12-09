"""Final measurement and batches (issues #7–#9).

POST /measurement/check            inspectors: one garment photo on the mat → cm per point → spec check;
                                   adds the garment to its batch and, once the batch's sample is
                                   complete, runs "batch.measured" workflows in the background
GET  /measurement/{id}             any role
GET  /batches?date=&line_id=       any role
GET  /batches/{id}                 any role
POST /batches/{id}/decision        managers and merchandisers: {"ship_decision": "ship" | "hold"}

The photo is not stored; the corrected mat image with the points drawn comes back once,
as a data URL. Size charts come from the style document (`size_chart`, `tolerance_cm`).
"""

from __future__ import annotations

import base64
from typing import Annotated, Any, Literal

import cv2
import numpy as np
from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel

from app import audit
from app.agents import runtime
from app.auth import AnyRole, Inspectors, User, require
from app.db import Doc, Store, factory_today, now_iso
from app.measurement.points import measure_garment
from app.measurement.spec import SizeChart, check_garment
from app.routers import StoreDep

router = APIRouter(tags=["measurement"])

MAX_BYTES = 15 * 1024 * 1024
IMAGE_TYPES = {"image/jpeg", "image/png", "image/webp"}
DEFAULT_SAMPLE_SIZE = 5  # garments measured per batch before it gets a pass/fail
Deciders = Annotated[User, Depends(require("manager", "merchandiser"))]


async def _read_photo(f: UploadFile) -> np.ndarray:
    if (f.content_type or "").lower() not in IMAGE_TYPES:
        raise HTTPException(415, detail={"message": "The photo must be a JPEG, PNG or WebP image"})
    data = await f.read(MAX_BYTES + 1)
    if not data:
        raise HTTPException(400, detail={"message": "The photo is empty"})
    if len(data) > MAX_BYTES:
        raise HTTPException(413, detail={"message": "The photo is over 15 MB"})
    image = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        raise HTTPException(400, detail={"message": "Could not read the photo"})
    return image


def _data_url(image_bgr: np.ndarray | None) -> str | None:
    if image_bgr is None:
        return None
    ok, buf = cv2.imencode(".jpg", image_bgr, [int(cv2.IMWRITE_JPEG_QUALITY), 85])
    return "data:image/jpeg;base64," + base64.b64encode(buf.tobytes()).decode() if ok else None


def _add_to_batch(
    store: Store,
    batch_id: str,
    style_id: str,
    line_id: str,
    size: str,
    threshold: float,
    sample_size: int,
    garment: dict[str, Any],
) -> Doc:
    """Add one checked garment to its batch. Retries if another check updated the batch at the same moment."""
    for _ in range(5):
        batch = store.get("batches", batch_id)
        if batch is None:
            batch = store.set(
                "batches",
                batch_id,
                {
                    "style_id": style_id,
                    "line_id": line_id,
                    "size": size,
                    "date": factory_today(),
                    "pieces_measured": 0,
                    "pieces_passed": 0,
                    "pieces_check_by_hand": 0,
                    "sample_size": sample_size,
                    "pass_rate": 0.0,
                    "failed_points": [],
                    "status": "measuring",
                    "ship_decision": "pending",
                    "measured_at": None,
                    "created_at": now_iso(),
                },
            )
        if (batch.get("style_id"), batch.get("size")) != (style_id, size):
            have = f"{batch.get('style_id')} size {batch.get('size')}"
            raise HTTPException(409, detail={"message": f"Batch {batch_id} is {have}, not {style_id} size {size}"})
        measured = int(batch.get("pieces_measured", 0)) + 1
        passed = int(batch.get("pieces_passed", 0)) + (garment["result"] == "pass")
        by_hand = int(batch.get("pieces_check_by_hand", 0)) + (garment["result"] == "check_by_hand")
        failed = {f["point"]: dict(f) for f in batch.get("failed_points") or []}
        for m in garment["measurements"]:
            if m["result"] != "fail":
                continue
            worst = failed.get(m["point"])
            if worst is None or abs(m["value_cm"] - m["spec_cm"]) > abs(worst["worst_cm"] - worst["spec_cm"]):
                failed[m["point"]] = {
                    "point": m["point"],
                    "spec_cm": m["spec_cm"],
                    "tolerance_cm": m["tolerance_cm"],
                    "worst_cm": m["value_cm"],
                }
        pass_rate = round(passed / measured, 3)
        sample = int(batch.get("sample_size") or sample_size)
        # Pieces sent to a hand check count as not passed until someone measures them.
        status = "measuring" if measured < sample else ("pass" if pass_rate >= threshold else "fail")
        updated = store.update_if(
            "batches",
            batch_id,
            {"pieces_measured": batch.get("pieces_measured", 0)},
            {
                "pieces_measured": measured,
                "pieces_passed": passed,
                "pieces_check_by_hand": by_hand,
                "pass_rate": pass_rate,
                "failed_points": list(failed.values()),
                "status": status,
                "measured_at": now_iso(),
            },
        )
        if updated:
            return updated
    raise HTTPException(409, detail={"message": f"Batch {batch_id} is busy, try again"})


@router.post("/measurement/check")
async def measurement_check(
    photo: Annotated[UploadFile, File(description="Garment laid flat on the measuring mat")],
    style_id: Annotated[str, Form()],
    line_id: Annotated[str, Form()],
    size: Annotated[str, Form()],
    batch_id: Annotated[str, Form()],
    store: StoreDep,
    user: Inspectors,
    background: BackgroundTasks,
) -> dict:
    style = store.get("styles", style_id)
    if not style:
        raise HTTPException(404, detail={"message": f"Style {style_id} not found"})
    if not store.get("lines", line_id):
        raise HTTPException(404, detail={"message": f"Line {line_id} not found"})
    try:
        chart = SizeChart.from_style(style, size)
    except KeyError:
        sizes = ", ".join(sorted((style.get("size_chart") or {}).keys())) or "none"
        raise HTTPException(
            422, detail={"message": f"{style_id} has no size chart for {size} (sizes: {sizes})"}
        ) from None
    batch_id = batch_id.strip()
    if not batch_id or len(batch_id) > 40:
        raise HTTPException(422, detail={"message": "Give a batch id (up to 40 characters)"})
    image = await _read_photo(photo)

    names = list(chart.measurements)
    result = measure_garment(image, names)
    points = result.points
    found = {m.name: m for m in points.measurements} if points else {}
    spec = check_garment(
        "g",
        {n: (found[n].length_cm if n in found else None) for n in names},
        chart,
        source_status={n: (found[n].status if n in found else "check_by_hand") for n in names},
    )
    rows = []
    for c in spec.measurements:
        m = found.get(c.name)
        rows.append(
            {
                "point": c.name,
                "value_cm": c.actual_cm,
                "spec_cm": c.target_cm,
                "tolerance_cm": c.tolerance_cm,
                "diff_cm": round(c.delta_cm, 1) if c.delta_cm is not None else None,
                "result": c.status,
                "confidence": m.confidence if m else 0.0,
                "points": [list(m.p1), list(m.p2)] if m else [],
            }
        )
    reasons = [result.message] if result.status != "ok" else []
    reasons += [
        f"{r['point'].replace('_', ' ')} {r['value_cm']} cm vs {r['spec_cm']} ± {r['tolerance_cm']}"
        for r in rows
        if r["result"] == "fail"
    ]
    confidences = [r["confidence"] for r in rows if r["points"]]
    doc = store.add(
        "measurements",
        {
            "batch_id": batch_id,
            "style_id": style_id,
            "line_id": line_id,
            "size": size,
            "date": factory_today(),
            "result": spec.status,
            "measurements": rows,
            "markers_found": len(result.mat.markers_found),
            "mat_quality": round(result.mat.quality_score, 2),
            "scale_px_per_cm": result.mat.px_per_cm,
            "check_by_hand": spec.status == "check_by_hand",
            "reasons": reasons,
            "model": points.model if points else None,
            "inspector_id": user.uid,
        },
        prefix="ms",
    )
    batch = _add_to_batch(
        store,
        batch_id,
        style_id,
        line_id,
        size,
        chart.ship_pass_rate_threshold,
        int(style.get("batch_sample_size") or DEFAULT_SAMPLE_SIZE),
        doc,
    )
    audit.record(
        store,
        actor=user.actor,
        action="measurement.checked",
        target=doc["id"],
        details={"batch_id": batch_id, "result": spec.status, "reasons": reasons, "batch_status": batch["status"]},
        model=doc["model"],
        confidence=min(confidences) if confidences else None,
        by=user.uid,
    )
    if batch["status"] in ("pass", "fail"):
        background.add_task(runtime.trigger_event, store, "batch.measured", batch_id, user.uid)
    return {**doc, "annotated_image": _data_url(points.annotated_bgr if points else None), "batch": batch}


@router.get("/measurement/{measurement_id}")
def get_measurement(measurement_id: str, store: StoreDep, user: AnyRole) -> dict:
    doc = store.get("measurements", measurement_id)
    if not doc:
        raise HTTPException(404, detail={"message": f"Measurement {measurement_id} not found"})
    return doc


@router.get("/batches")
def list_batches(store: StoreDep, user: AnyRole, date: str | None = None, line_id: str | None = None) -> list[dict]:
    where = []
    if date:
        where.append(("date", "==", date))
    if line_id:
        where.append(("line_id", "==", line_id))
    docs = store.query("batches", where=where)
    docs.sort(key=lambda d: d.get("measured_at") or d.get("created_at") or "", reverse=True)
    return docs


@router.get("/batches/{batch_id}")
def get_batch(batch_id: str, store: StoreDep, user: AnyRole) -> dict:
    doc = store.get("batches", batch_id)
    if not doc:
        raise HTTPException(404, detail={"message": f"Batch {batch_id} not found"})
    return doc


class BatchDecision(BaseModel):
    ship_decision: Literal["ship", "hold"]
    note: str = ""


@router.post("/batches/{batch_id}/decision")
def decide_batch(batch_id: str, body: BatchDecision, store: StoreDep, user: Deciders) -> dict:
    batch = store.get("batches", batch_id)
    if not batch:
        raise HTTPException(404, detail={"message": f"Batch {batch_id} not found"})
    updated = store.set(
        "batches",
        batch_id,
        {
            "ship_decision": body.ship_decision,
            "decided_by": user.uid,
            "decided_at": now_iso(),
            "decision_note": body.note[:300],
        },
        merge=True,
    )
    audit.record(
        store,
        actor=user.actor,
        action=f"batch.{body.ship_decision}",
        target=batch_id,
        details={"status": batch.get("status"), "pass_rate": batch.get("pass_rate"), "note": body.note[:300]},
        by=user.uid,
    )
    return updated
