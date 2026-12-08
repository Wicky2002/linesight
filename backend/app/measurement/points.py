"""Points of measure: Gemini finds landmarks, OpenCV turns them into centimetres."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

import cv2
import numpy as np

from app.config import settings
from app.measurement.mat import RectifyResult, rectify_mat

Status = Literal["ok", "check_by_hand"]

MEASUREMENT_NAMES = ("chest", "body_length", "sleeve", "hem")
CONFIDENCE_THRESHOLD = 0.5

POINTS_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "measurements": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {
                        "type": "string",
                        "enum": list(MEASUREMENT_NAMES),
                    },
                    "p1": {
                        "type": "object",
                        "properties": {
                            "x": {"type": "number"},
                            "y": {"type": "number"},
                        },
                        "required": ["x", "y"],
                    },
                    "p2": {
                        "type": "object",
                        "properties": {
                            "x": {"type": "number"},
                            "y": {"type": "number"},
                        },
                        "required": ["x", "y"],
                    },
                    "confidence": {"type": "number"},
                    "unclear": {"type": "boolean"},
                },
                "required": ["name", "p1", "p2", "confidence", "unclear"],
            },
        },
        "notes": {"type": "string"},
    },
    "required": ["measurements"],
}

POINTS_PROMPT = (
    "This is a top-down photo of a garment laid flat on a measuring mat. "
    "Image coordinates: origin at the top-left, x right, y down, units are pixels. "
    "Find these four measurements as straight line segments between two endpoints:\n"
    "- chest: left underarm seam to right underarm seam (full width across the chest)\n"
    "- body_length: centre of the neckline/collar to the bottom hem at centre front\n"
    "- sleeve: shoulder seam to cuff end on one sleeve (prefer the clearer sleeve)\n"
    "- hem: left hem edge to right hem edge along the bottom\n"
    "Return pixel coordinates for each endpoint. "
    "Set unclear=true and lower confidence when a landmark is occluded or ambiguous. "
    "Reply only with JSON matching the schema."
)

# BGR colours for the annotated UI image
_COLORS = {
    "chest": (40, 120, 220),
    "body_length": (60, 180, 80),
    "sleeve": (200, 120, 40),
    "hem": (180, 60, 180),
}


@dataclass
class MeasurementResult:
    name: str
    p1_px: tuple[float, float]
    p2_px: tuple[float, float]
    length_cm: float
    confidence: float
    status: Status


@dataclass
class PointsResult:
    status: Status
    measurements: list[MeasurementResult]
    annotated_bgr: np.ndarray | None
    message: str


GeminiCaller = Callable[[np.ndarray], dict[str, Any]]


def _encode_jpeg(image_bgr: np.ndarray, quality: int = 90) -> bytes:
    ok, buf = cv2.imencode(".jpg", image_bgr, [int(cv2.IMWRITE_JPEG_QUALITY), quality])
    if not ok:
        raise RuntimeError("Failed to encode image as JPEG")
    return buf.tobytes()


def call_gemini_points(image_bgr: np.ndarray, model: str | None = None) -> dict[str, Any]:
    """Ask Gemini for the four point pairs on a rectified garment image."""
    if not settings.gemini_api_key:
        raise RuntimeError("GEMINI_API_KEY is not set")

    from google import genai
    from google.genai import types

    client = genai.Client(api_key=settings.gemini_api_key)
    jpeg = _encode_jpeg(image_bgr)
    response = client.models.generate_content(
        model=model or settings.gemini_model,
        contents=[
            types.Part.from_bytes(data=jpeg, mime_type="image/jpeg"),
            POINTS_PROMPT,
        ],
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_json_schema=POINTS_SCHEMA,
            temperature=0,
        ),
    )
    return json.loads(response.text or "{}")


def pixel_distance(p1: tuple[float, float], p2: tuple[float, float]) -> float:
    return float(np.hypot(p2[0] - p1[0], p2[1] - p1[1]))


def px_to_cm(distance_px: float, px_per_cm: float) -> float:
    if px_per_cm <= 0:
        raise ValueError("px_per_cm must be positive")
    return distance_px / px_per_cm


def annotate_measurements(image_bgr: np.ndarray, measurements: list[MeasurementResult]) -> np.ndarray:
    """Draw measurement point pairs and labels for the UI."""
    out = image_bgr.copy()
    h, w = out.shape[:2]
    scale = max(h, w) / 800.0
    thickness = max(1, int(round(2 * scale)))
    radius = max(3, int(round(5 * scale)))
    font_scale = max(0.4, 0.5 * scale)

    for m in measurements:
        color = _COLORS.get(m.name, (0, 0, 0))
        p1 = (int(round(m.p1_px[0])), int(round(m.p1_px[1])))
        p2 = (int(round(m.p2_px[0])), int(round(m.p2_px[1])))
        cv2.line(out, p1, p2, color, thickness, cv2.LINE_AA)
        cv2.circle(out, p1, radius, color, -1, cv2.LINE_AA)
        cv2.circle(out, p2, radius, color, -1, cv2.LINE_AA)
        mid = ((p1[0] + p2[0]) // 2, (p1[1] + p2[1]) // 2)
        label = f"{m.name}: {m.length_cm:.1f} cm"
        if m.status != "ok":
            label += " ?"
        cv2.putText(
            out,
            label,
            (mid[0] + 6, mid[1] - 6),
            cv2.FONT_HERSHEY_SIMPLEX,
            font_scale,
            color,
            max(1, thickness - 1),
            cv2.LINE_AA,
        )
    return out


def _parse_raw_measurements(
    raw: dict[str, Any],
    px_per_cm: float,
    image_shape: tuple[int, ...],
) -> list[MeasurementResult]:
    h, w = image_shape[:2]
    by_name: dict[str, MeasurementResult] = {}

    for item in raw.get("measurements") or []:
        name = str(item.get("name", ""))
        if name not in MEASUREMENT_NAMES or name in by_name:
            continue
        try:
            p1 = (float(item["p1"]["x"]), float(item["p1"]["y"]))
            p2 = (float(item["p2"]["x"]), float(item["p2"]["y"]))
            confidence = float(item.get("confidence", 0.0))
            unclear = bool(item.get("unclear", False))
        except (KeyError, TypeError, ValueError):
            continue

        # Clamp to image bounds for safety
        p1 = (min(max(p1[0], 0.0), w - 1.0), min(max(p1[1], 0.0), h - 1.0))
        p2 = (min(max(p2[0], 0.0), w - 1.0), min(max(p2[1], 0.0), h - 1.0))

        length_cm = px_to_cm(pixel_distance(p1, p2), px_per_cm)
        status: Status = "check_by_hand" if unclear or confidence < CONFIDENCE_THRESHOLD else "ok"
        by_name[name] = MeasurementResult(
            name=name,
            p1_px=p1,
            p2_px=p2,
            length_cm=length_cm,
            confidence=confidence,
            status=status,
        )

    return [by_name[n] for n in MEASUREMENT_NAMES if n in by_name]


def points_of_measure(
    rectified_bgr: np.ndarray,
    px_per_cm: float,
    *,
    gemini_caller: GeminiCaller | None = None,
) -> PointsResult:
    """Run Gemini points-of-measure on a rectified mat image and convert to cm."""
    caller = gemini_caller or call_gemini_points
    try:
        raw = caller(rectified_bgr)
    except Exception as exc:  # network / API failures → hand check
        return PointsResult(
            status="check_by_hand",
            measurements=[],
            annotated_bgr=None,
            message=f"Gemini points-of-measure failed: {exc}",
        )

    measurements = _parse_raw_measurements(raw, px_per_cm, rectified_bgr.shape)
    if len(measurements) < len(MEASUREMENT_NAMES):
        missing = [n for n in MEASUREMENT_NAMES if n not in {m.name for m in measurements}]
        annotated = annotate_measurements(rectified_bgr, measurements) if measurements else None
        return PointsResult(
            status="check_by_hand",
            measurements=measurements,
            annotated_bgr=annotated,
            message=f"Missing measurements: {', '.join(missing)}",
        )

    if any(m.status != "ok" for m in measurements):
        unclear = [m.name for m in measurements if m.status != "ok"]
        return PointsResult(
            status="check_by_hand",
            measurements=measurements,
            annotated_bgr=annotate_measurements(rectified_bgr, measurements),
            message=f"Unclear measurements: {', '.join(unclear)}",
        )

    return PointsResult(
        status="ok",
        measurements=measurements,
        annotated_bgr=annotate_measurements(rectified_bgr, measurements),
        message="All four measurements converted to cm",
    )


@dataclass
class GarmentMeasureResult:
    status: Status
    mat: RectifyResult
    points: PointsResult | None
    message: str


def measure_garment(
    image_bgr: np.ndarray,
    *,
    gemini_caller: GeminiCaller | None = None,
    px_per_cm: float | None = None,
) -> GarmentMeasureResult:
    """Full path: rectify mat → Gemini points → cm + annotated image."""
    mat = rectify_mat(image_bgr, px_per_cm=px_per_cm or 20.0)
    if mat.status != "ok" or mat.rectified is None or mat.px_per_cm is None:
        return GarmentMeasureResult(
            status="check_by_hand",
            mat=mat,
            points=None,
            message=mat.message,
        )

    points = points_of_measure(mat.rectified, mat.px_per_cm, gemini_caller=gemini_caller)
    return GarmentMeasureResult(
        status=points.status,
        mat=mat,
        points=points,
        message=points.message,
    )
