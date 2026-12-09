"""Time study endpoints (issue #4).

POST  /time-study        engineers: multipart video + style_id, operation_id, line_id, fps, rating,
                         allowance -> Gemini times every cycle (#1), SMV and unusual-cycle flags (#2).
                         The video is written to a temp file, sent to Gemini, then deleted here and
                         at Gemini; only the timings are saved (time_studies).
GET   /time-study/{id}   anyone with a role
PATCH /time-study/{id}   engineers: {"excluded_cycles": [3], "rating": 1.1, "allowance": 0.15}
                         -> SMV recomputed from the saved cycles; no new Gemini call.

Rates are fractions: rating 1.10 = 110 %, allowance 0.15 = 15 %. SMV is in minutes (2 decimals).
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from app import audit, gemini, uploads
from app.auth import AnyRole, Engineers
from app.config import settings
from app.db import Doc, Store, factory_today, now_iso
from app.insights import study_tasks
from app.routers import StoreDep
from app.time_study.gemini import MAX_FPS, MIN_FPS, TimeStudyError, VideoTiming, analyze_video
from app.time_study.smv import DEFAULT_ALLOWANCE, DEFAULT_RATING, NoAcceptedCyclesError, compute_smv

# Room for the form fields around the video in a multipart body.
FORM_OVERHEAD_BYTES = 1024 * 1024

router = APIRouter(prefix="/time-study", tags=["time study"])

MAX_VIDEO_BYTES = 500 * 1024 * 1024  # a 2-minute 4K phone clip is ~400 MB
TOO_BIG = "The video is over 500 MB. Film 1-2 minutes."
CHUNK = 1024 * 1024
VIDEO_SUFFIXES = {"video/mp4": ".mp4", "video/quicktime": ".mov", "video/webm": ".webm", "video/x-m4v": ".m4v"}
# Plausible bounds; outside them the number is a typo, not a judgement.
RATING_RANGE = (0.5, 1.5)
ALLOWANCE_RANGE = (0.0, 1.0)


class TimeStudyUpdate(BaseModel):
    excluded_cycles: list[int] | None = Field(None, description="Cycle indexes to leave out, e.g. [3]")
    rating: float | None = Field(None, ge=RATING_RANGE[0], le=RATING_RANGE[1], description="1.10 = 110 %")
    allowance: float | None = Field(None, ge=ALLOWANCE_RANGE[0], le=ALLOWANCE_RANGE[1], description="0.15 = 15 %")


class UploadRequest(BaseModel):
    content_type: str
    size: int = Field(..., ge=1)


@router.post("/upload-url")
def upload_url(body: UploadRequest, user: Engineers) -> dict[str, Any]:
    """A signed URL to PUT a big video straight to Cloud Storage (see app/uploads.py)."""
    mime = body.content_type.lower()
    if mime not in VIDEO_SUFFIXES:
        raise HTTPException(415, detail={"message": "The video must be an MP4, MOV, WebM or M4V file"})
    if body.size > MAX_VIDEO_BYTES:
        raise HTTPException(413, detail={"message": TOO_BIG})
    if not uploads.enabled():
        raise HTTPException(
            409, detail={"message": "Videos over 30 MB need a storage bucket (UPLOAD_BUCKET) on the server."}
        )
    upload_id = uploads.new_id(VIDEO_SUFFIXES[mime])
    try:
        url = uploads.signed_put_url(upload_id, mime)
    except Exception as exc:  # no credentials or no permission to sign
        raise HTTPException(503, detail={"message": f"Could not prepare the upload: {exc}"[:300]}) from exc
    return {"upload_id": upload_id, "url": url, "headers": {"Content-Type": mime}}


@router.post("")
async def create_time_study(
    style_id: Annotated[str, Form()],
    operation_id: Annotated[str, Form()],
    line_id: Annotated[str, Form()],
    store: StoreDep,
    user: Engineers,
    fps: Annotated[float | None, Form(ge=MIN_FPS, le=MAX_FPS, description="Default: TIME_STUDY_FPS (2)")] = None,
    rating: Annotated[float, Form(ge=RATING_RANGE[0], le=RATING_RANGE[1])] = DEFAULT_RATING,
    allowance: Annotated[float, Form(ge=ALLOWANCE_RANGE[0], le=ALLOWANCE_RANGE[1])] = DEFAULT_ALLOWANCE,
    video: Annotated[
        UploadFile | None, File(description="1-2 minutes of one operation, phone held still, no faces")
    ] = None,
    upload_id: Annotated[str | None, Form(description="Instead of video: an id from /time-study/upload-url")] = None,
) -> Doc:
    operation = store.get("operations", operation_id)
    if not operation or operation.get("style_id") != style_id:
        raise HTTPException(404, detail={"message": f"Operation {operation_id} of style {style_id} not found"})
    if not store.get("lines", line_id):
        raise HTTPException(404, detail={"message": f"Line {line_id} not found"})

    if video is not None:
        path = await _save_upload(video)
    elif upload_id:
        path = await run_in_threadpool(_fetch_upload, upload_id)
    else:
        raise HTTPException(422, detail={"message": "Send the video, or an upload_id from /time-study/upload-url"})
    try:
        timing = await run_in_threadpool(analyze_video, path, operation=operation.get("name"), fps=fps)
    except TimeStudyError as exc:
        raise HTTPException(503, detail={"message": str(exc)}) from exc
    finally:
        path.unlink(missing_ok=True)
        if upload_id:
            await run_in_threadpool(uploads.delete, upload_id)

    doc = _from_timing(timing)
    doc.update(
        style_id=style_id,
        operation_id=operation_id,
        operation=operation.get("name"),
        line_id=line_id,
        date=factory_today(),
        by=user.uid,
    )
    _apply_smv(doc, excluded=[], rating=rating, allowance=allowance)
    doc = store.add("time_studies", doc, prefix="ts")
    study_tasks.close_for_study(store, doc)
    audit.record(
        store,
        actor="ai:time_study",
        action="time_study.analyzed",
        target=doc["id"],
        details={
            "operation_id": operation_id,
            "cycles": len(doc["cycles"]),
            "smv": doc["smv"],
            "fps": doc["fps"],
            "check_by_hand": doc["check_by_hand"],
            "video_deleted": doc["video_deleted"],
        },
        model=timing.model,
        confidence=timing.confidence,
        by=user.uid,
    )
    return doc


@router.post("/live-token")
def live_token(user: Engineers) -> dict[str, str]:
    """Voice review (#24): a short-lived, one-use Gemini Live token for the browser, never the API key."""
    try:
        token = gemini.live_token(settings.live_model)
    except gemini.GeminiError as exc:
        raise HTTPException(503, detail={"message": str(exc)}) from exc
    return {"token": token, "model": settings.live_model}


@router.get("/{study_id}")
def get_time_study(study_id: str, store: StoreDep, user: AnyRole) -> Doc:
    return _get(store, study_id)


@router.patch("/{study_id}")
def update_time_study(study_id: str, body: TimeStudyUpdate, store: StoreDep, user: Engineers) -> Doc:
    doc = _get(store, study_id)
    excluded = body.excluded_cycles if body.excluded_cycles is not None else _excluded(doc)
    rating = body.rating if body.rating is not None else doc["rating"]
    allowance = body.allowance if body.allowance is not None else doc["allowance"]
    known = {c["index"] for c in doc["cycles"]}
    unknown = sorted(set(excluded) - known)
    if unknown:
        raise HTTPException(422, detail={"message": f"This study has no cycle {unknown}"})
    if doc["cycles"] and known <= set(excluded):
        raise HTTPException(422, detail={"message": "Keep at least one cycle to work out the SMV"})

    before = {"excluded": _excluded(doc), "rating": doc["rating"], "allowance": doc["allowance"], "smv": doc["smv"]}
    _apply_smv(doc, excluded=excluded, rating=rating, allowance=allowance)
    doc["updated_at"] = now_iso()
    doc = store.set("time_studies", study_id, doc)
    audit.record(
        store,
        actor=user.actor,
        action="time_study.updated",
        target=study_id,
        details={"before": before, "excluded": excluded, "rating": rating, "allowance": allowance, "smv": doc["smv"]},
        by=user.uid,
    )
    return doc


async def reject_oversized_uploads(request: Request, call_next):
    """HTTP middleware: refuse a too-big video from its Content-Length, before the body is read.

    The multipart body is parsed (and spooled to disk) before the route runs, so the size
    check in _save_upload alone would only fire after the whole upload had been written.
    Uploads without a Content-Length still hit that check.
    """
    if request.method == "POST" and request.url.path.rstrip("/") == router.prefix:
        length = request.headers.get("content-length", "")
        if length.isdigit() and int(length) > MAX_VIDEO_BYTES + FORM_OVERHEAD_BYTES:
            return JSONResponse({"detail": {"message": TOO_BIG}}, status_code=413)
    return await call_next(request)


async def _save_upload(video: UploadFile) -> Path:
    """Stream the upload to a temp file (videos are too big to hold in memory). Caller deletes it."""
    mime = (video.content_type or "").lower()
    if mime not in VIDEO_SUFFIXES:
        raise HTTPException(415, detail={"message": "The video must be an MP4, MOV, WebM or M4V file"})
    fd, name = tempfile.mkstemp(prefix="linesight-", suffix=VIDEO_SUFFIXES[mime])
    path = Path(name)
    size = 0
    try:
        with os.fdopen(fd, "wb") as out:
            while chunk := await video.read(CHUNK):
                size += len(chunk)
                if size > MAX_VIDEO_BYTES:
                    raise HTTPException(413, detail={"message": TOO_BIG})
                out.write(chunk)
        if size == 0:
            raise HTTPException(400, detail={"message": "The video is empty"})
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return path


def _fetch_upload(upload_id: str) -> Path:
    if not uploads.valid_id(upload_id):
        raise HTTPException(422, detail={"message": "Unknown upload"})
    fd, name = tempfile.mkstemp(prefix="linesight-", suffix=Path(upload_id).suffix)
    os.close(fd)
    path = Path(name)
    try:
        size = uploads.download(upload_id, path, MAX_VIDEO_BYTES)
    except uploads.UploadsOff as exc:
        path.unlink(missing_ok=True)
        raise HTTPException(409, detail={"message": str(exc)}) from exc
    except FileNotFoundError:
        path.unlink(missing_ok=True)
        raise HTTPException(404, detail={"message": "The upload was not found: upload the video again"}) from None
    except ValueError:
        path.unlink(missing_ok=True)
        raise HTTPException(413, detail={"message": TOO_BIG}) from None
    if size == 0:
        path.unlink(missing_ok=True)
        raise HTTPException(400, detail={"message": "The video is empty"})
    return path


def _from_timing(timing: VideoTiming) -> Doc:
    """The saved fields from Gemini's timing; SMV fields are added by _apply_smv."""
    return {
        "fps": timing.fps,
        "video_seconds": round(timing.video_seconds, 1),
        "cycles": [
            {
                "index": c.index,
                "start_s": c.start_s,
                "end_s": c.end_s,
                "duration_s": round(c.duration_s, 2),
                "complete": c.complete,
                "elements": [
                    {"name": e.name, "start_s": e.start_s, "end_s": e.end_s, "duration_s": round(e.duration_s, 2)}
                    for e in c.elements
                ],
            }
            for c in timing.cycles
        ],
        "confidence": round(timing.confidence, 3),
        "notes": timing.notes,
        "ai_check_by_hand": timing.check_by_hand or not timing.video_deleted,
        "ai_reasons": [
            *timing.reasons,
            *([] if timing.video_deleted else ["Gemini could not delete the video; it deletes uploads after 48 hours"]),
        ],
        "model": timing.model,
        "elapsed_s": round(timing.elapsed_s, 1),
        "video_deleted": timing.video_deleted,
    }


def _apply_smv(doc: Doc, *, excluded: list[int], rating: float, allowance: float) -> None:
    """(Re)work out SMV, flags and check_by_hand on a study document, in place."""
    for cycle in doc["cycles"]:  # older documents (the seed) only have start and end
        cycle.setdefault("duration_s", round(cycle["end_s"] - cycle["start_s"], 2))
    durations = {c["index"]: c["duration_s"] for c in doc["cycles"]}
    reasons = list(doc.get("ai_reasons", []))
    try:
        result = compute_smv(durations, rating=rating, allowance=allowance, exclude=excluded)
    except (NoAcceptedCyclesError, ValueError):  # nothing left to time, or a cycle Gemini got wrong
        result = None
    flags = {f.index: f for f in result.flags} if result else {}
    for cycle in doc["cycles"]:
        flag = flags.get(cycle["index"])
        cycle["flag"] = flag.kind if flag else None
        cycle["flag_reason"] = flag.reason if flag else None
        cycle["excluded"] = cycle["index"] in set(excluded)
    doc.update(
        rating=rating,
        allowance=allowance,
        excluded_cycles=sorted(set(excluded)),
        median_cycle_s=round(result.median_cycle_s, 2) if result else None,
        observed_min=round(result.observed_min, 4) if result else None,
        basic_min=round(result.basic_min, 4) if result else None,
        smv=result.smv if result else None,
        flags=[f.reason for f in result.flags] if result else [],
        check_by_hand=bool(doc.get("ai_check_by_hand")) or result is None,
        reasons=reasons if result else [*reasons, "No cycles to work out the SMV from"],
    )


def _excluded(doc: Doc) -> list[int]:
    return [c["index"] for c in doc["cycles"] if c.get("excluded")]


def _get(store: Store, study_id: str) -> dict[str, Any]:
    doc = store.get("time_studies", study_id)
    if not doc or "cycles" not in doc:
        raise HTTPException(404, detail={"message": f"Time study {study_id} not found"})
    return doc
