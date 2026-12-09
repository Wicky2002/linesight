"""Compare a piece photo with the golden sample using Gemini (issue #6).

Result rules (applied here, not left to the model):
- Photo too blurry or too dark (checked locally with OpenCV)  -> check_by_hand, Gemini is not called.
- Gemini says the photo is unusable, or confidence < MIN_CONFIDENCE -> check_by_hand.
- Any major or critical defect -> fail. Only minor defects -> pass (they are still listed).
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from app import gemini
from app.config import settings

DEFECT_TYPES = ("skipped_stitches", "wrinkled_seam", "crooked_pocket", "loose_threads", "stain", "other")
DefectType = Literal["skipped_stitches", "wrinkled_seam", "crooked_pocket", "loose_threads", "stain", "other"]
Severity = Literal["minor", "major", "critical"]

CHECKLIST = {
    "skipped_stitches": "a gap where the needle missed; the stitch line is broken or stitches are longer",
    "wrinkled_seam": "puckering or waves along a seam that the golden sample does not have",
    "crooked_pocket": "pocket, placket or label not square or not in the same place as the golden sample",
    "loose_threads": "untrimmed thread ends longer than about 1 cm",
    "stain": "oil, dirt or colour marks on the fabric",
}


class Defect(BaseModel):
    type: DefectType
    description: str = ""
    # [ymin, xmin, ymax, xmax] on the PIECE photo, scaled 0-1000 (Gemini's native box format).
    box_2d: list[int] = Field(default_factory=list)
    severity: Severity = "major"
    likely_operation_id: str | None = None
    confidence: float = Field(0.0, ge=0, le=1)


class QualityResult(BaseModel):
    result: Literal["pass", "fail", "check_by_hand"]
    defects: list[Defect] = Field(default_factory=list)
    likely_operation_id: str | None = None
    confidence: float = Field(0.0, ge=0, le=1)
    check_by_hand: bool = False
    reasons: list[str] = Field(default_factory=list, description="Why a person should look, if they should")
    notes: str = ""
    image_quality: dict[str, Any] = Field(default_factory=dict)


def schema(operation_ids: list[str]) -> dict:
    op_ids = operation_ids or ["unknown"]
    return {
        "type": "object",
        "properties": {
            "photo_usable": {"type": "boolean", "description": "false if blurry, cropped, wrong garment or too dark"},
            "same_garment_view": {"type": "boolean", "description": "both photos show the same side of the garment"},
            "defects": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "type": {"type": "string", "enum": list(DEFECT_TYPES)},
                        "description": {"type": "string"},
                        "box_2d": {
                            "type": "array",
                            "items": {"type": "integer"},
                            "description": "[ymin, xmin, ymax, xmax] on the piece photo, 0-1000",
                        },
                        "severity": {"type": "string", "enum": ["minor", "major", "critical"]},
                        "likely_operation_id": {"type": "string", "enum": op_ids},
                        "confidence": {"type": "number"},
                    },
                    "required": ["type", "description", "box_2d", "severity", "likely_operation_id", "confidence"],
                },
            },
            "confidence": {"type": "number", "description": "0-1, how sure you are of the whole judgement"},
            "notes": {"type": "string"},
        },
        "required": ["photo_usable", "same_garment_view", "defects", "confidence", "notes"],
    }


SYSTEM = """You are a garment quality inspector on a sewing line.
You get two photos: first the GOLDEN SAMPLE (a perfect piece), then the PIECE to check.
Compare the piece with the golden sample and report only real sewing or fabric defects.

Defect checklist:
{checklist}
Use "other" only for a clear defect not on the list.

Ignore differences in lighting, folds from handling, camera angle and background.
For each defect give a tight box on the PIECE photo as [ymin, xmin, ymax, xmax] scaled 0-1000,
a severity (minor: cosmetic, fix on the line; major: needs rework; critical: cannot be sold),
and the sewing operation that most likely caused it, chosen from:
{operations}
If the piece looks the same as the golden sample, return no defects.
Set photo_usable to false if you cannot judge the piece. Be honest about confidence."""


def image_quality(data: bytes) -> dict[str, Any]:
    """Local sharpness and brightness check, so a bad photo never gets a confident AI verdict."""
    import cv2
    import numpy as np

    img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_GRAYSCALE)
    if img is None:
        return {"readable": False, "sharpness": 0.0, "brightness": 0.0, "ok": False}
    h, w = img.shape[:2]
    if w > 1000:  # compare sharpness at a fixed size
        img = cv2.resize(img, (1000, int(h * 1000 / w)), interpolation=cv2.INTER_AREA)
    sharpness = float(cv2.Laplacian(img, cv2.CV_64F).var())
    brightness = float(img.mean())
    ok = sharpness >= settings.blur_threshold and 40 <= brightness <= 235
    return {"readable": True, "sharpness": round(sharpness, 1), "brightness": round(brightness, 1), "ok": ok}


def check_piece(
    piece: bytes,
    piece_mime: str,
    golden: bytes,
    golden_mime: str,
    operations: list[dict[str, Any]],
) -> QualityResult:
    quality = image_quality(piece)
    if not quality["ok"]:
        why = "Photo could not be read" if not quality["readable"] else "Photo is too blurry or too dark"
        return QualityResult(
            result="check_by_hand",
            check_by_hand=True,
            reasons=[f"{why}; retake it or check the piece by hand."],
            image_quality=quality,
        )

    ops_text = "\n".join(f"- {o['id']}: {o['name']}" for o in operations) or "- unknown: not listed"
    checklist = "\n".join(f"- {k}: {v}" for k, v in CHECKLIST.items())
    data = gemini.generate_json(
        [
            "GOLDEN SAMPLE:",
            gemini.image_part(golden, golden_mime),
            "PIECE TO CHECK:",
            gemini.image_part(piece, piece_mime),
        ],
        schema([o["id"] for o in operations]),
        system=SYSTEM.format(checklist=checklist, operations=ops_text),
    )
    return interpret(data, quality, {o["id"] for o in operations})


def interpret(data: dict[str, Any], quality: dict[str, Any], operation_ids: set[str]) -> QualityResult:
    """Turn Gemini's raw answer into a decision. Kept separate so it is easy to test."""
    defects = []
    for raw in data.get("defects") or []:
        d = Defect.model_validate(
            {
                **raw,
                "confidence": min(max(float(raw.get("confidence", 0)), 0), 1),
                "box_2d": [min(max(int(v), 0), 1000) for v in (raw.get("box_2d") or [])][:4],
            }
        )
        if d.likely_operation_id not in operation_ids:
            d.likely_operation_id = None
        defects.append(d)

    confidence = min(max(float(data.get("confidence", 0)), 0), 1)
    reasons = []
    if not data.get("photo_usable", True):
        reasons.append("The AI could not judge this photo.")
    if not data.get("same_garment_view", True):
        reasons.append("The photo does not show the same view as the golden sample.")
    if confidence < settings.min_confidence:
        reasons.append(f"The AI is not sure ({confidence:.0%} confidence).")

    serious = [d for d in defects if d.severity in ("major", "critical")]
    if reasons:
        result = "check_by_hand"
    elif serious:
        result = "fail"
    else:
        result = "pass"

    # The step to blame: the most confident serious defect, else any defect.
    ranked = sorted(serious or defects, key=lambda d: d.confidence, reverse=True)
    likely = next((d.likely_operation_id for d in ranked if d.likely_operation_id), None)

    return QualityResult(
        result=result,
        defects=defects,
        likely_operation_id=likely,
        confidence=confidence,
        check_by_hand=result == "check_by_hand",
        reasons=reasons,
        notes=str(data.get("notes", ""))[:500],
        image_quality=quality,
    )
