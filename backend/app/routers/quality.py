"""Inline quality endpoint (issue #6).

POST /quality/check   inspectors: multipart piece (photo), golden (photo), style_id, line_id
                      -> saved inspection with pass / fail / check_by_hand; then runs active
                      "inspection.completed" workflows and the role helpers in the background (#14, #15)
GET  /quality/inspections?line_id=&date=   anyone with a role; recent inspections, newest first
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, File, Form, HTTPException, UploadFile
from starlette.concurrency import run_in_threadpool

from app import audit
from app.agents import coordinator, runtime
from app.auth import AnyRole, Inspectors
from app.config import settings
from app.db import factory_today
from app.gemini import GeminiError
from app.quality.check import check_piece
from app.routers import StoreDep

router = APIRouter(prefix="/quality", tags=["quality"])

MAX_BYTES = 10 * 1024 * 1024
IMAGE_TYPES = {"image/jpeg", "image/png", "image/webp", "image/heic", "image/heif"}


async def _read_image(f: UploadFile, label: str) -> tuple[bytes, str]:
    mime = (f.content_type or "").lower()
    if mime not in IMAGE_TYPES:
        raise HTTPException(415, detail={"message": f"{label} must be a JPEG, PNG, WebP or HEIC photo"})
    data = await f.read(MAX_BYTES + 1)
    if not data:
        raise HTTPException(400, detail={"message": f"{label} is empty"})
    if len(data) > MAX_BYTES:
        raise HTTPException(413, detail={"message": f"{label} is over 10 MB"})
    return data, mime


@router.post("/check")
async def quality_check(
    piece: Annotated[UploadFile, File(description="Photo of the piece to check")],
    golden: Annotated[UploadFile, File(description="Photo of the golden sample, same view")],
    style_id: Annotated[str, Form()],
    line_id: Annotated[str, Form()],
    store: StoreDep,
    user: Inspectors,
    background: BackgroundTasks,
) -> dict:
    style = store.get("styles", style_id)
    if not style:
        raise HTTPException(404, detail={"message": f"Style {style_id} not found"})
    if not store.get("lines", line_id):
        raise HTTPException(404, detail={"message": f"Line {line_id} not found"})
    piece_bytes, piece_mime = await _read_image(piece, "piece")
    golden_bytes, golden_mime = await _read_image(golden, "golden")

    operations = sorted(store.query("operations", where=[("style_id", "==", style_id)]), key=lambda o: o["sequence"])
    try:
        result = await run_in_threadpool(check_piece, piece_bytes, piece_mime, golden_bytes, golden_mime, operations)
    except GeminiError as exc:
        raise HTTPException(503, detail={"message": str(exc)}) from exc

    # Photos are not stored: only the verdict is kept.
    inspection = store.add(
        "inspections",
        {
            "style_id": style_id,
            "line_id": line_id,
            "date": factory_today(),
            "inspector_id": user.uid,
            "source": "ai",
            **result.model_dump(),
        },
        prefix="in",
    )
    audit.record(
        store,
        actor="ai:quality",
        action="quality.check",
        target=inspection["id"],
        details={
            "result": result.result,
            "defects": len(result.defects),
            "confidence": result.confidence,
            "line_id": line_id,
            "reasons": result.reasons,
        },
        model=settings.gemini_model if result.image_quality.get("ok") else None,
        confidence=result.confidence,
        by=user.uid,
    )
    background.add_task(runtime.trigger_event, store, "inspection.completed", inspection["id"], user.uid)
    # Role helpers (#15): a repeat defect at one step opens a ticket and tells the supervisor.
    background.add_task(
        coordinator.handle_event, store, {"type": "inspection.completed", "inspection_id": inspection["id"]}, user.uid
    )
    return inspection


@router.get("/inspections")
def list_inspections(
    store: StoreDep,
    user: AnyRole,
    line_id: str | None = None,
    date: str | None = None,
    limit: int = 50,
) -> list[dict]:
    where = []
    if line_id:
        where.append(("line_id", "==", line_id))
    if date:
        where.append(("date", "==", date))
    docs = store.query("inspections", where=where)
    docs.sort(key=lambda d: d["created_at"], reverse=True)
    return docs[: max(1, min(limit, 200))]
