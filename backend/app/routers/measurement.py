"""Measurement HTTP API: spec check + batch ship/hold."""

from __future__ import annotations

import uuid
from typing import Annotated, Any

import cv2
import numpy as np
from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field

from app.measurement.batch import run_batch_check
from app.measurement.points import measure_garment
from app.measurement.spec import load_size_chart
from app.measurement.store import get_batch
from app.quality.check import check_defects

router = APIRouter(tags=["measurement"])


class GarmentMeasurementIn(BaseModel):
    garment_id: str | None = None
    measurements: dict[str, float | None] = Field(default_factory=dict)
    source_status: dict[str, str] = Field(default_factory=dict)
    defects: dict[str, Any] | None = None


class BatchCheckIn(BaseModel):
    style_id: str | None = None
    size: str | None = None
    batch_id: str | None = None
    chart_path: str | None = None
    ship_pass_rate_threshold: float | None = None
    garments: list[GarmentMeasurementIn]


def _decode_upload(data: bytes) -> np.ndarray:
    arr = np.frombuffer(data, dtype=np.uint8)
    image = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if image is None:
        raise HTTPException(status_code=400, detail="Could not decode uploaded image")
    return image


@router.post("/measurement/check")
async def measurement_check(body: BatchCheckIn) -> dict[str, Any]:
    """Spec-check a batch of (pre-measured) garments and save the batch."""
    chart = load_size_chart(body.chart_path)
    if body.style_id and body.style_id != chart.style_id:
        raise HTTPException(
            status_code=400,
            detail=f"style_id {body.style_id!r} does not match chart {chart.style_id!r}",
        )
    if not body.garments:
        raise HTTPException(status_code=400, detail="garments must not be empty")

    result = run_batch_check(
        garments=[g.model_dump() for g in body.garments],
        chart=chart,
        batch_id=body.batch_id,
        ship_pass_rate_threshold=body.ship_pass_rate_threshold,
        persist=True,
    )
    return result.to_dict()


@router.post("/measurement/check-photos")
async def measurement_check_photos(
    files: Annotated[list[UploadFile], File()],
    style_id: Annotated[str | None, Form()] = None,
    batch_id: Annotated[str | None, Form()] = None,
    chart_path: Annotated[str | None, Form()] = None,
    ship_pass_rate_threshold: Annotated[float | None, Form()] = None,
) -> dict[str, Any]:
    """Run mat + points-of-measure + spec check on uploaded photos.

    Requires ``GEMINI_API_KEY`` for live landmark detection. Prefer
    ``POST /measurement/check`` with numeric measurements for CI / demos without Gemini.
    """
    if not files:
        raise HTTPException(status_code=400, detail="At least one image is required")

    chart = load_size_chart(chart_path)
    if style_id and style_id != chart.style_id:
        raise HTTPException(
            status_code=400,
            detail=f"style_id {style_id!r} does not match chart {chart.style_id!r}",
        )

    batch_id = batch_id or str(uuid.uuid4())
    garments: list[dict[str, Any]] = []

    for index, upload in enumerate(files):
        data = await upload.read()
        image = _decode_upload(data)
        measured = measure_garment(image)
        defects = check_defects(image, style_id=chart.style_id).to_dict()

        lengths: dict[str, float | None] = {}
        source_status: dict[str, str] = {}
        if measured.points is not None:
            for m in measured.points.measurements:
                lengths[m.name] = m.length_cm
                source_status[m.name] = m.status
        else:
            for name in chart.measurements:
                lengths[name] = None
                source_status[name] = "check_by_hand"

        garments.append(
            {
                "garment_id": f"{batch_id}-{index + 1}",
                "measurements": lengths,
                "source_status": source_status,
                "defects": defects,
            }
        )

    result = run_batch_check(
        garments=garments,
        chart=chart,
        batch_id=batch_id,
        ship_pass_rate_threshold=ship_pass_rate_threshold,
        persist=True,
    )
    return result.to_dict()


@router.get("/batches/{batch_id}")
def read_batch(batch_id: str) -> dict[str, Any]:
    record = get_batch(batch_id)
    if record is None:
        raise HTTPException(status_code=404, detail=f"Batch {batch_id!r} not found")
    return record


@router.get("/measurement/chart")
def read_default_chart() -> dict[str, Any]:
    """Return the sample buyer size chart (handy for the UI)."""
    return load_size_chart().to_dict()
