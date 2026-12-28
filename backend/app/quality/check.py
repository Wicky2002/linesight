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
    "skipped_stitches": (
        "the stitch line is not as regular as the golden sample: a gap where the needle missed, a broken "
        "or missing stitch, stitches longer, shorter, thicker or more uneven, or a seam that wanders"
    ),
    "wrinkled_seam": "puckering, gathering, waves or a raised ridge along a seam that the golden sample does not have",
    "crooked_pocket": "pocket, placket or label not square or not in the same place as the golden sample",
    "loose_threads": "a thread end, loop or tail that lies on or hangs off the fabric",
    "stain": "any oil, dirt or colour mark on the fabric, even a small spot",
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
    # Gemini model that answered, for the audit log; None if Gemini was not asked. Not part of the saved result.
    model: str | None = Field(None, exclude=True)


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


SYSTEM = """You are a strict garment quality inspector on a sewing line.
You get the GOLDEN SAMPLE (a perfect piece) and the PIECE to check. Each is sent twice: the
original photo, then an enhanced copy (enlarged, contrast boosted) so thread the same colour as
the fabric is easier to see. Use the enhanced copies to look; the boxes refer to the PIECE photo.
Photos may be close-ups of a single seam, so a defect can be small in the frame and still matter.

Inspect in this order:
1. Find each seam in the golden sample and note how its stitches look: length, spacing, thickness,
   how straight the line is, and how flat the fabric lies beside it.
2. Follow the same seam on the piece from one end to the other, stitch by stitch, and compare.
   Any stitch that is missing, broken, bunched, longer, thicker or out of line is a defect.
3. Check the fabric beside the seam for puckering, ridges or gathering.
4. Check the whole photo for spots, marks and thread ends or loops.

Defect checklist:
{checklist}
Use "other" only for a clear defect not on the list.

Ignore differences in lighting, camera angle, background and the fabric's own weave texture.
For each defect give a tight box on the PIECE photo as [ymin, xmin, ymax, xmax] scaled 0-1000,
a severity and the sewing operation that most likely caused it, chosen from:
{operations}
Severity: minor = only visible on very close inspection, no rework; major = a buyer could notice it
or it needs rework (any irregular seam, puckering, visible stain or thread tail is major);
critical = cannot be sold (hole, open seam, large stain).
Only return no defects if every stitch and the fabric match the golden sample.
Set photo_usable to false if you cannot judge the piece. Lower your confidence when a difference
is so faint you cannot tell if it is a defect, rather than calling the piece good."""


def enhance(data: bytes, min_side: int = 768) -> bytes | None:
    """Enlarge small photos and boost local contrast (CLAHE), so same-colour thread stands out.

    Returns PNG bytes, or None if the image cannot be read. Proportions are kept, so a box
    given on the enhanced copy matches the original (boxes are 0-1000 scaled).
    """
    import cv2
    import numpy as np

    img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        return None
    h, w = img.shape[:2]
    scale = max(1.0, min_side / min(h, w))
    if scale > 1:
        img = cv2.resize(img, (round(w * scale), round(h * scale)), interpolation=cv2.INTER_CUBIC)
    lab = cv2.cvtColor(img, cv2.COLOR_BGR2LAB)
    lum, a, b = cv2.split(lab)
    lum = cv2.createCLAHE(clipLimit=3.0, tileGridSize=(8, 8)).apply(lum)
    img = cv2.cvtColor(cv2.merge((lum, a, b)), cv2.COLOR_LAB2BGR)
    ok, buf = cv2.imencode(".png", img)
    return buf.tobytes() if ok else None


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
    contents: list[Any] = ["GOLDEN SAMPLE:", gemini.image_part(golden, golden_mime, high_res=True)]
    golden_enh = enhance(golden)
    if golden_enh:
        contents += ["GOLDEN SAMPLE, enhanced:", gemini.image_part(golden_enh, "image/png", high_res=True)]
    contents += ["PIECE TO CHECK:", gemini.image_part(piece, piece_mime, high_res=True)]
    piece_enh = enhance(piece)
    if piece_enh:
        contents += ["PIECE TO CHECK, enhanced:", gemini.image_part(piece_enh, "image/png", high_res=True)]
    data = gemini.generate_json(
        contents,
        schema([o["id"] for o in operations]),
        system=SYSTEM.format(checklist=checklist, operations=ops_text),
        model=settings.quality_model or None,
    )
    result = interpret(data, quality, {o["id"] for o in operations})
    result.model = gemini.last_model_used or settings.quality_model or settings.gemini_model
    return result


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
