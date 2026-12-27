"""Inline quality endpoint (issue #6).

POST /quality/check   inspectors: multipart piece (photo), golden (photo), style_id, line_id
                      -> saved inspection with pass / fail / check_by_hand; then runs active
                      "inspection.completed" workflows and the role helpers in the background (#14, #15)
GET  /quality/inspections?line_id=&date=   anyone with a role; recent inspections, newest first
POST /quality/inspections/{id}/review       inspectors, supervisors, managers: agree, or give the right answer
GET  /quality/scores?style_id=              anyone: Gemini vs the anomaly model on the inspectors' labels
POST /quality/models                        engineers, managers: train the anomaly model on good photos
GET  /quality/models                        anyone: models and how they were trained (no weights)
GET  /quality/models/{style_id}?view=       anyone: the full model, for checking pieces offline on a tablet
POST /quality/offline                       inspectors: results a tablet made with no network
POST /quality/manual                        inspectors: a result said aloud ("minor stain, left pocket") or typed
POST /quality/live-token                    inspectors: one-use Gemini Live token for hands-free inspection

How the anomaly model and Gemini share the work: app/quality/screening.py.
"""

from __future__ import annotations

from typing import Annotated, Literal

import cv2
import numpy as np
from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from app import audit, gemini
from app.agents import coordinator, runtime
from app.auth import AnyRole, Inspectors, User, require
from app.config import settings
from app.db import Doc, Store, factory_today, now_iso
from app.gemini import GeminiError
from app.quality import anomaly, screening
from app.quality.check import CHECKLIST, QualityResult, check_piece, image_quality
from app.routers import StoreDep

Reviewers = Annotated[User, Depends(require("inspector", "supervisor", "manager"))]
Trainers = Annotated[User, Depends(require("engineer", "manager"))]
MAX_TRAIN_PHOTOS = 300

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
        result, extra = await run_in_threadpool(
            _check_with_model, store, style_id, piece_bytes, piece_mime, golden_bytes, golden_mime, operations
        )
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
            **extra,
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
        model=settings.gemini_model if extra.get("gemini") else None,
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


def _decode(data: bytes) -> np.ndarray | None:
    return cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_COLOR)


def _png(image: np.ndarray) -> bytes:
    return cv2.imencode(".png", image)[1].tobytes()


def _check_with_model(
    store: Store,
    style_id: str,
    piece: bytes,
    piece_mime: str,
    golden: bytes,
    golden_mime: str,
    operations: list[dict],
) -> tuple[QualityResult, Doc]:
    """The anomaly model first (if the style has one), then Gemini where needed. See screening.py."""
    model_doc = store.get("anomaly_models", screening.model_id(style_id))
    piece_bgr = _decode(piece) if model_doc else None
    if piece_bgr is None:
        result = check_piece(piece, piece_mime, golden, golden_mime, operations)
        return result, {"gemini": _said(result), "screened_by": "gemini"}

    found = anomaly.score(anomaly.Model.from_doc(model_doc), piece_bgr)
    policy = screening.scores(store, style_id)
    extra: Doc = {"anomaly": found.to_dict()}
    if not found.flagged and policy["skip_gemini_when_normal"]:
        quality = image_quality(piece)
        if quality["ok"]:
            ratio = found.score / found.threshold
            note = f"Passed by the anomaly model ({ratio:.0%} of its threshold); Gemini was not needed."
            return (
                QualityResult(
                    result="pass", confidence=round(max(0.5, 1 - ratio / 2), 2), notes=note, image_quality=quality
                ),
                {**extra, "screened_by": "anomaly"},
            )
    golden_bgr = _decode(golden)
    if found.flagged and found.box and golden_bgr is not None:
        # Zoom Gemini in on the flagged area, next to the same area of the golden sample.
        part, where = anomaly.crop(piece_bgr, found.box)
        gold = cv2.resize(golden_bgr, (piece_bgr.shape[1], piece_bgr.shape[0]))
        gold_part = gold[where[0] : where[2], where[1] : where[3]]
        result = check_piece(_png(part), "image/png", _png(gold_part), "image/png", operations)
        for d in result.defects:
            d.box_2d = anomaly.box_to_full(d.box_2d, where, piece_bgr.shape)
        extra["gemini_zoomed_to"] = found.box
    else:
        result = check_piece(piece, piece_mime, golden, golden_mime, operations)
    extra.update(gemini=_said(result), screened_by="anomaly+gemini")
    if found.flagged and result.result == "pass":
        if policy["anomaly_flags_are_notes"]:
            result.notes = (result.notes + " The anomaly model flagged an area, but it is often wrong here.").strip()
        else:
            result.result = "check_by_hand"
            result.check_by_hand = True
            result.reasons.append(
                "The anomaly model found something unusual (marked on the photo) that the AI did not name: "
                "look at it and record what it is."
            )
    return result, extra


def _said(result: QualityResult) -> Doc:
    return {"result": result.result, "defects": sorted({d.type for d in result.defects})}


class Review(BaseModel):
    agree: bool
    true_result: Literal["pass", "fail"] | None = None
    true_defects: list[str] = Field(default_factory=list, max_length=10)
    note: str = Field("", max_length=300)


@router.post("/inspections/{inspection_id}/review")
def review_inspection(inspection_id: str, body: Review, store: StoreDep, user: Reviewers) -> dict:
    ins = store.get("inspections", inspection_id)
    if not ins:
        raise HTTPException(404, detail={"message": f"Inspection {inspection_id} not found"})
    unknown = [d for d in body.true_defects if d not in CHECKLIST and d != "other"]
    if unknown:
        raise HTTPException(422, detail={"message": f"Unknown defect type: {', '.join(unknown)}"})
    if body.agree:
        if ins.get("result") not in ("pass", "fail"):
            raise HTTPException(
                422, detail={"message": "Nothing to agree with: say whether the piece passed or failed"}
            )
        true_result = ins["result"]
        true_defects = body.true_defects or sorted(
            {d["type"] for d in ins.get("defects", []) if d.get("severity") in ("major", "critical")}
        )
    else:
        if body.true_result is None:
            raise HTTPException(422, detail={"message": "Give the right answer: pass or fail"})
        true_result, true_defects = body.true_result, body.true_defects
    if true_result == "pass":
        true_defects = []
    review = {
        "true_result": true_result,
        "true_defects": true_defects,
        "agreed": body.agree,
        "note": body.note,
        "by": user.uid,
        "at": now_iso(),
    }
    updated = store.set("inspections", inspection_id, {"review": review}, merge=True)
    audit.record(
        store,
        actor=user.actor,
        action="quality.reviewed",
        target=inspection_id,
        details={"agreed": body.agree, "was": ins.get("result"), "now": true_result, "defects": true_defects},
        by=user.uid,
    )
    return updated


@router.get("/scores")
def quality_scores(store: StoreDep, user: AnyRole, style_id: str | None = None) -> dict:
    return screening.scores(store, style_id)


def _summary(doc: Doc) -> Doc:
    return {k: v for k, v in doc.items() if k not in ("bank", "mean", "std", "detail", "network")}


@router.post("/models")
async def train_model(
    photos: Annotated[list[UploadFile], File(description="Photos of GOOD pieces, same view and station")],
    style_id: Annotated[str, Form()],
    store: StoreDep,
    user: Trainers,
    view: Annotated[str, Form(max_length=20, pattern=r"^[a-z_]+$")] = "front",
) -> dict:
    if not store.get("styles", style_id):
        raise HTTPException(404, detail={"message": f"Style {style_id} not found"})
    if len(photos) > MAX_TRAIN_PHOTOS:
        raise HTTPException(413, detail={"message": f"Up to {MAX_TRAIN_PHOTOS} photos at a time"})
    images = []
    for f in photos:
        data, _ = await _read_image(f, f.filename or "photo")
        image = _decode(data)
        if image is None:
            raise HTTPException(400, detail={"message": f"Could not read {f.filename}"})
        images.append(image)
    try:
        model = await run_in_threadpool(anomaly.train, images, style_id, view)
    except ValueError as exc:
        raise HTTPException(422, detail={"message": str(exc)}) from exc
    doc = store.set(
        "anomaly_models",
        screening.model_id(style_id, view),
        {**model.to_doc(), "trained_by": user.uid, "trained_at": now_iso()},
    )
    audit.record(
        store,
        actor=user.actor,
        action="quality.model_trained",
        target=doc["id"],
        details={"photos": len(images), "threshold": doc["threshold"], "bank": doc["bank_rows"]},
        by=user.uid,
    )
    return _summary(doc)


@router.get("/models")
def list_models(store: StoreDep, user: AnyRole) -> list[dict]:
    return [_summary(d) for d in store.query("anomaly_models")]


@router.get("/models/{style_id}")
def get_model(style_id: str, store: StoreDep, user: AnyRole, view: str = "front") -> dict:
    doc = store.get("anomaly_models", screening.model_id(style_id, view))
    if not doc:
        raise HTTPException(404, detail={"message": f"No anomaly model for {style_id} ({view}) yet"})
    return {k: v for k, v in doc.items() if k != "network"}  # runs on the server only: spare tablets the download


class OfflineResult(BaseModel):
    style_id: str
    line_id: str
    checked_at: str = Field(..., max_length=40)
    flagged: bool
    score: float
    threshold: float
    box: list[float] | None = None
    note: str = Field("", max_length=300)


@router.post("/offline")
def upload_offline(
    results: list[OfflineResult], store: StoreDep, user: Inspectors, background: BackgroundTasks
) -> dict:
    """Pieces a tablet checked with the anomaly model while the network was down.

    A flagged piece is saved as check_by_hand: the model can say "unusual" but not what is wrong.
    """
    if len(results) > 500:
        raise HTTPException(413, detail={"message": "Up to 500 results at a time"})
    saved = []
    for r in results:
        if not store.get("lines", r.line_id) or not store.get("styles", r.style_id):
            raise HTTPException(404, detail={"message": f"Unknown line {r.line_id} or style {r.style_id}"})
        doc = store.add(
            "inspections",
            {
                "style_id": r.style_id,
                "line_id": r.line_id,
                "date": r.checked_at[:10] if len(r.checked_at) >= 10 else factory_today(),
                "inspector_id": user.uid,
                "source": "offline",
                "result": "check_by_hand" if r.flagged else "pass",
                "check_by_hand": r.flagged,
                "defects": [],
                "likely_operation_id": None,
                "confidence": round(max(0.0, 1 - r.score / r.threshold / 2), 2) if r.threshold else 0.0,
                "reasons": ["Flagged by the offline anomaly model: look at the marked area."] if r.flagged else [],
                "notes": r.note,
                "anomaly": {"score": r.score, "threshold": r.threshold, "flagged": r.flagged, "box": r.box},
                "screened_by": "anomaly",
                "checked_at": r.checked_at,
            },
            prefix="in",
        )
        saved.append(doc["id"])
        background.add_task(runtime.trigger_event, store, "inspection.completed", doc["id"], user.uid)
    audit.record(
        store,
        actor=user.actor,
        action="quality.offline_upload",
        target=user.uid,
        details={"count": len(saved)},
        by=user.uid,
    )
    return {"saved": saved}


class SpokenDefect(BaseModel):
    type: str
    severity: Literal["minor", "major", "critical"] = "major"
    location: str = Field("", max_length=80)
    likely_operation_id: str | None = None


class ManualResult(BaseModel):
    style_id: str
    line_id: str
    result: Literal["pass", "fail"]
    defects: list[SpokenDefect] = Field(default_factory=list, max_length=10)
    note: str = Field("", max_length=300)
    source: Literal["voice", "manual"] = "voice"


@router.post("/manual")
def record_manual(body: ManualResult, store: StoreDep, user: Inspectors, background: BackgroundTasks) -> dict:
    """The inspector's own verdict, hands-free. It is a person's judgement, so it is also its own label."""
    if not store.get("styles", body.style_id) or not store.get("lines", body.line_id):
        raise HTTPException(404, detail={"message": f"Unknown style {body.style_id} or line {body.line_id}"})
    ops = {o["id"] for o in store.query("operations", where=[("style_id", "==", body.style_id)])}
    defects = []
    for d in body.defects:
        if d.type not in CHECKLIST and d.type != "other":
            raise HTTPException(422, detail={"message": f"Unknown defect type {d.type}"})
        defects.append(
            {
                "type": d.type,
                "severity": d.severity,
                "description": d.location,
                "box_2d": [],
                "likely_operation_id": d.likely_operation_id if d.likely_operation_id in ops else None,
                "confidence": 1.0,
            }
        )
    serious = [d for d in defects if d["severity"] in ("major", "critical")]
    result = "fail" if body.result == "fail" and (serious or not defects) else "pass"
    likely = next((d["likely_operation_id"] for d in serious or defects if d["likely_operation_id"]), None)
    doc = store.add(
        "inspections",
        {
            "style_id": body.style_id,
            "line_id": body.line_id,
            "date": factory_today(),
            "inspector_id": user.uid,
            "source": body.source,
            "result": result,
            "check_by_hand": False,
            "defects": defects,
            "likely_operation_id": likely,
            "confidence": 1.0,
            "reasons": [],
            "notes": body.note,
            "screened_by": "inspector",
        },
        prefix="in",
    )
    audit.record(
        store,
        actor=user.actor,
        action=f"quality.{body.source}",
        target=doc["id"],
        details={"result": result, "defects": [d["type"] for d in defects], "line_id": body.line_id},
        by=user.uid,
    )
    background.add_task(runtime.trigger_event, store, "inspection.completed", doc["id"], user.uid)
    background.add_task(
        coordinator.handle_event, store, {"type": "inspection.completed", "inspection_id": doc["id"]}, user.uid
    )
    return doc


@router.post("/live-token")
def inspector_live_token(user: Inspectors) -> dict[str, str]:
    try:
        token = gemini.live_token(settings.live_model)
    except gemini.GeminiError as exc:
        raise HTTPException(503, detail={"message": str(exc)}) from exc
    return {"token": token, "model": settings.live_model}
