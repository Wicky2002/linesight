"""Orchestrate garment measurements → spec check → batch recommendation."""

from __future__ import annotations

import uuid
from typing import Any

import numpy as np

from app.measurement.spec import (
    BatchCheck,
    GarmentCheck,
    SizeChart,
    check_batch,
    check_garment,
    load_size_chart,
)
from app.measurement.store import save_batch
from app.quality.check import DefectResult, check_defects


def _defects_for_image(
    image_bgr: np.ndarray | None,
    *,
    style_id: str | None,
    defects_override: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if defects_override is not None:
        return defects_override
    if image_bgr is None:
        return DefectResult(status="skipped", message="No image for defect check").to_dict()
    return check_defects(image_bgr, style_id=style_id).to_dict()


def evaluate_garment_input(
    item: dict[str, Any],
    chart: SizeChart,
) -> GarmentCheck:
    """Build a GarmentCheck from a JSON garment payload (pre-measured lengths)."""
    garment_id = str(item.get("garment_id") or uuid.uuid4())
    measured_raw = item.get("measurements") or {}
    measured: dict[str, float | None] = {str(k): (float(v) if v is not None else None) for k, v in measured_raw.items()}
    source_status = {str(k): str(v) for k, v in (item.get("source_status") or {}).items()}
    defects = _defects_for_image(
        None,
        style_id=chart.style_id,
        defects_override=item.get("defects"),
    )
    return check_garment(
        garment_id,
        measured,
        chart,
        source_status=source_status,
        defects=defects,
    )


def run_batch_check(
    *,
    garments: list[dict[str, Any]],
    chart: SizeChart | None = None,
    chart_path: str | None = None,
    batch_id: str | None = None,
    ship_pass_rate_threshold: float | None = None,
    persist: bool = True,
) -> BatchCheck:
    """Evaluate a list of garment measurement payloads and optionally persist."""
    chart = chart or load_size_chart(chart_path)
    batch_id = batch_id or str(uuid.uuid4())
    checked = [evaluate_garment_input(g, chart) for g in garments]
    result = check_batch(
        batch_id,
        checked,
        chart,
        ship_pass_rate_threshold=ship_pass_rate_threshold,
    )
    if persist:
        save_batch(result.to_dict())
    return result
