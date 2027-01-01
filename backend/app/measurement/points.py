"""Points of measure: Gemini finds landmarks, OpenCV turns them into centimetres.

Gemini gets the corrected (top-down) mat photo and returns each measurement as two points
in its native coordinate convention, ``[y, x]`` on a 0–1000 scale of the image (the same as
the quality check's ``box_2d``). Because the image is the corrected mat, 0–1000 maps
linearly onto the mat's centimetres.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any, Literal

import cv2
import numpy as np

from app.measurement import plausible
from app.measurement.mat import DEFAULT_PX_PER_CM, RectifyResult, rectify_mat

Status = Literal["ok", "check_by_hand"]

# Where each point of measure goes on a garment laid flat. Size charts name their points
# with these keys (see the style's size_chart in app/seed_data.py).
POINT_GUIDE: dict[str, str] = {
    "chest_width": "left underarm point to right underarm point, straight across the chest",
    "body_length": "highest point of the shoulder next to the collar, straight down to the bottom hem",
    "sleeve_length": "shoulder seam to the end of the sleeve hem, along the top of one sleeve",
    "hem_width": "left side seam to right side seam along the bottom hem",
}
MEASUREMENT_NAMES: tuple[str, ...] = ("chest_width", "body_length", "sleeve_length")
CONFIDENCE_THRESHOLD = 0.5
# Asked more than once, two answers must be this close for a measurement to count.
AGREE_CM = 1.5

_PALETTE = [(40, 120, 220), (60, 180, 80), (200, 120, 40), (180, 60, 180)]


def points_schema(names: Sequence[str]) -> dict[str, Any]:
    point = {"type": "array", "items": {"type": "number"}, "minItems": 2, "maxItems": 2}
    return {
        "type": "object",
        "properties": {
            "measurements": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string", "enum": list(names)},
                        "p1": point,
                        "p2": point,
                        "confidence": {"type": "number"},
                        "unclear": {"type": "boolean"},
                    },
                    "required": ["name", "p1", "p2", "confidence", "unclear"],
                },
            },
            "garment_found": {"type": "boolean"},
            "notes": {"type": "string"},
        },
        "required": ["measurements", "garment_found"],
    }


def points_prompt(names: Sequence[str]) -> str:
    lines = "\n".join(f"- {n}: {POINT_GUIDE.get(n, n.replace('_', ' '))}" for n in names)
    return (
        "This is a top-down photo of one garment laid flat inside a measuring area (printed markers "
        "in the corners). Find these measurements as straight segments between two points:\n"
        f"{lines}\n"
        "Give each point as [y, x] normalised to 0-1000 over this image (0,0 = top-left). "
        "Set unclear=true and a low confidence when a point is hidden, folded or ambiguous. "
        "Set garment_found=false if there is no flat garment in the image. Reply only with JSON."
    )


@dataclass
class MeasurementResult:
    name: str
    # Endpoints on the corrected image, [y, x] in 0–1000 (what the UI draws)
    p1: tuple[float, float]
    p2: tuple[float, float]
    length_cm: float
    confidence: float
    status: Status
    uncertainty_cm: float | None = None  # expanded, k=2 (about 95%)
    snapped: tuple[bool, bool] = (False, False)  # did each end move to the garment edge
    gemini_length_cm: float | None = None  # before snapping
    answers_cm: list[float] = field(default_factory=list)  # every answer's length, when asked more than once
    doubt: str = ""  # why it needs a hand check, in plain words

    def px(self, shape: tuple[int, ...]) -> tuple[tuple[int, int], tuple[int, int]]:
        """Endpoints as (x, y) pixels on an image of this shape."""
        h, w = shape[:2]

        def to_px(p: tuple[float, float]) -> tuple[int, int]:
            return int(round(p[1] / 1000 * (w - 1))), int(round(p[0] / 1000 * (h - 1)))

        return to_px(self.p1), to_px(self.p2)


@dataclass
class PointsResult:
    status: Status
    measurements: list[MeasurementResult]
    annotated_bgr: np.ndarray | None
    message: str
    model: str | None = None
    missing: list[str] = field(default_factory=list)
    failed: bool = False  # Gemini did not answer at all


# Takes the corrected image and the point names, returns Gemini's raw JSON.
GeminiCaller = Callable[[np.ndarray, Sequence[str]], dict[str, Any]]


def encode_jpeg(image_bgr: np.ndarray, quality: int = 90) -> bytes:
    ok, buf = cv2.imencode(".jpg", image_bgr, [int(cv2.IMWRITE_JPEG_QUALITY), quality])
    if not ok:
        raise RuntimeError("Failed to encode image as JPEG")
    return buf.tobytes()


def call_gemini_points(image_bgr: np.ndarray, names: Sequence[str]) -> dict[str, Any]:
    """Ask Gemini for the point pairs on a corrected mat image (shared client: IPv4 fix, timeout, retries)."""
    from app import gemini

    return gemini.generate_json(
        [gemini.image_part(encode_jpeg(image_bgr), "image/jpeg", high_res=True), points_prompt(names)],
        points_schema(names),
    )


def segment_cm(p1: tuple[float, float], p2: tuple[float, float], width_cm: float, height_cm: float) -> float:
    """Length in cm of a segment given as [y, x] 0–1000 points on a corrected image of width_cm × height_cm."""
    dy = (p2[0] - p1[0]) / 1000 * height_cm
    dx = (p2[1] - p1[1]) / 1000 * width_cm
    return float(np.hypot(dx, dy))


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

    for i, m in enumerate(measurements):
        color = _PALETTE[i % len(_PALETTE)]
        a, b = m.px(out.shape)
        cv2.line(out, a, b, color, thickness, cv2.LINE_AA)
        cv2.circle(out, a, radius, color, -1, cv2.LINE_AA)
        cv2.circle(out, b, radius, color, -1, cv2.LINE_AA)
        mid = ((a[0] + b[0]) // 2, (a[1] + b[1]) // 2)
        pm = f" ± {m.uncertainty_cm:.1f}" if m.uncertainty_cm is not None else ""
        label = f"{m.name.replace('_', ' ')}: {m.length_cm:.1f}{pm} cm" + ("" if m.status == "ok" else " ?")
        cv2.putText(
            out, label, (mid[0] + 6, mid[1] - 6), cv2.FONT_HERSHEY_SIMPLEX, font_scale, color, thickness, cv2.LINE_AA
        )
    return out


def _point(value: Any) -> tuple[float, float]:
    y, x = (float(v) for v in value)
    return min(max(y, 0.0), 1000.0), min(max(x, 0.0), 1000.0)


def parse_measurements(
    raw: dict[str, Any], names: Sequence[str], width_cm: float, height_cm: float
) -> list[MeasurementResult]:
    """Gemini's JSON → one MeasurementResult per requested name (first answer wins), in `names` order."""
    by_name: dict[str, MeasurementResult] = {}
    for item in raw.get("measurements") or []:
        name = str(item.get("name", ""))
        if name not in names or name in by_name:
            continue
        try:
            p1, p2 = _point(item["p1"]), _point(item["p2"])
            confidence = float(item.get("confidence", 0.0))
            unclear = bool(item.get("unclear", False))
        except (KeyError, TypeError, ValueError):
            continue
        by_name[name] = MeasurementResult(
            name=name,
            p1=p1,
            p2=p2,
            length_cm=round(segment_cm(p1, p2, width_cm, height_cm), 1),
            confidence=confidence,
            status="check_by_hand" if unclear or confidence < CONFIDENCE_THRESHOLD else "ok",
        )
    return [by_name[n] for n in names if n in by_name]


def points_of_measure(
    rectified_bgr: np.ndarray,
    px_per_cm: float,
    names: Sequence[str] = MEASUREMENT_NAMES,
    *,
    gemini_caller: GeminiCaller | None = None,
) -> PointsResult:
    """Run Gemini points-of-measure on a corrected mat image and convert to cm."""
    from app.config import settings

    h, w = rectified_bgr.shape[:2]
    width_cm, height_cm = w / px_per_cm, h / px_per_cm
    caller = gemini_caller or call_gemini_points
    try:
        raw = caller(rectified_bgr, names)
    except Exception as exc:  # network / API failures → hand check
        return PointsResult("check_by_hand", [], None, f"Gemini points of measure failed: {exc}", failed=True)

    if gemini_caller:
        model = None
    else:
        from app import gemini as gemini_mod

        model = gemini_mod.answered_by() or settings.gemini_model

    if raw.get("garment_found") is False:
        return PointsResult("check_by_hand", [], None, "No flat garment found on the mat", model, list(names))

    return _judge(rectified_bgr, parse_measurements(raw, names, width_cm, height_cm), names, model)


def _judge(
    image_bgr: np.ndarray, measurements: list[MeasurementResult], names: Sequence[str], model: str | None
) -> PointsResult:
    """Status, message and marked-up photo for a set of measurements."""
    annotated = annotate_measurements(image_bgr, measurements) if measurements else None
    missing = [n for n in names if n not in {m.name for m in measurements}]
    if missing:
        msg = f"Could not find: {', '.join(n.replace('_', ' ') for n in missing)}"
        return PointsResult("check_by_hand", measurements, annotated, msg, model, missing)
    unclear = [m for m in measurements if m.status != "ok"]
    if unclear:
        said = [m.name.replace("_", " ") + (f" ({m.doubt})" if m.doubt else "") for m in unclear]
        msg = f"Not sure about: {', '.join(said)}"
        return PointsResult("check_by_hand", measurements, annotated, msg, model)
    return PointsResult("ok", measurements, annotated, "All points found", model)


@dataclass
class GarmentMeasureResult:
    status: Status
    mat: RectifyResult
    points: PointsResult | None
    message: str


def measure_garment(
    image_bgr: np.ndarray,
    names: Sequence[str] = MEASUREMENT_NAMES,
    *,
    gemini_caller: GeminiCaller | None = None,
    px_per_cm: float | None = None,
    asks: int | None = None,
) -> GarmentMeasureResult:
    """Full path: correct the mat → Gemini points (asked `asks` times at once) → cm + annotated image."""
    from app.config import settings

    mat = rectify_mat(image_bgr, px_per_cm=px_per_cm or DEFAULT_PX_PER_CM)
    if mat.status != "ok" or mat.rectified is None or mat.px_per_cm is None:
        return GarmentMeasureResult(status="check_by_hand", mat=mat, points=None, message=mat.message)

    rectified, scale = mat.rectified, mat.px_per_cm

    def ask(_: int) -> PointsResult:
        return points_of_measure(rectified, scale, names, gemini_caller=gemini_caller)

    asks = max(1, asks or settings.measure_asks)
    with ThreadPoolExecutor(asks) as pool:
        answers = list(pool.map(ask, range(asks)))
    for a in answers:
        if a.measurements:
            refine(a, mat, image_bgr.shape)
    points = combine(answers, rectified, scale, names)
    return GarmentMeasureResult(status=points.status, mat=mat, points=points, message=points.message)


def combine(
    answers: Sequence[PointsResult], image_bgr: np.ndarray, px_per_cm: float, names: Sequence[str]
) -> PointsResult:
    """One result from several answers to the same question.

    Lines that cannot be right are set aside first (plausible.py). Of the rest, the middle answer is
    used, and it needs a second one within AGREE_CM of it. Otherwise a person measures that point.
    With a single ask there is no second answer to wait for: only the plausibility check applies.
    """
    usable = [a for a in answers if a.measurements]
    if not usable:
        return next((a for a in answers if not a.failed), answers[0])
    h, w = image_bgr.shape[:2]
    need = min(2, len(answers))
    mask = plausible.garment_mask(image_bgr)
    options: dict[str, list[MeasurementResult]] = {n: [] for n in names}
    for a in usable:
        wrong = plausible.problems(mask, a.measurements, w / px_per_cm, h / px_per_cm)
        for m in a.measurements:
            if m.name in wrong:
                m.status, m.doubt = "check_by_hand", wrong[m.name]
            options[m.name].append(m)

    chosen = []
    for found in options.values():
        if not found:
            continue
        good = sorted((m for m in found if m.status == "ok"), key=lambda m: m.length_cm)
        pick = good[(len(good) - 1) // 2] if good else found[0]
        if len(answers) > 1:
            pick.answers_cm = [m.length_cm for m in found]
        if good:
            agree = [m.length_cm for m in good if abs(m.length_cm - pick.length_cm) <= AGREE_CM]
            if len(agree) < need:
                pick.status = "check_by_hand"
                pick.doubt = (
                    f"answers from {good[0].length_cm} to {good[-1].length_cm} cm"
                    if len(good) > 1
                    else "only one usable answer"
                )
            elif pick.uncertainty_cm is not None:
                pick.uncertainty_cm = round(max(pick.uncertainty_cm, max(agree) - min(agree)), 2)
        chosen.append(pick)
    models = " + ".join(sorted({a.model for a in usable if a.model})) or None
    return _judge(image_bgr, chosen, names, models)


def refine(points: PointsResult, mat: RectifyResult, photo_shape: tuple[int, ...]) -> None:
    """Snap each end to the garment edge, recompute the lengths and give each one ± U (in place)."""
    from app.measurement import snap

    image = mat.rectified
    assert image is not None and mat.px_per_cm
    h, w = image.shape[:2]
    sigma_mat = snap.mat_sigma_cm(mat.reprojection_px, snap.cm_per_image_px(mat.homography, photo_shape))

    def to_norm(px: tuple[float, float]) -> tuple[float, float]:
        return (
            min(max(px[1] / (h - 1) * 1000, 0.0), 1000.0),
            min(max(px[0] / (w - 1) * 1000, 0.0), 1000.0),
        )

    for m in points.measurements:
        a, b = m.px(image.shape)
        s1 = snap.snap_point(image, a, b, mat.px_per_cm, m.confidence)
        s2 = snap.snap_point(image, b, a, mat.px_per_cm, m.confidence)
        m.gemini_length_cm = m.length_cm
        m.p1, m.p2 = to_norm(s1.point_px), to_norm(s2.point_px)
        m.length_cm = round(segment_cm(m.p1, m.p2, w / mat.px_per_cm, h / mat.px_per_cm), 1)
        m.snapped = (s1.edge_strength > 0, s2.edge_strength > 0)
        m.uncertainty_cm = snap.expanded(s1.sigma_cm, s2.sigma_cm, sigma_mat)
    points.annotated_bgr = annotate_measurements(image, points.measurements)
