"""Catch points of measure that cannot be right, without asking the AI again.

Gemini sometimes puts a point on the floor beside the garment, or runs the body length from one
shoulder to the opposite corner, and is still confident about it. Edge snapping only moves a point
by up to 1.5 cm, so it cannot repair that. Two checks here, both plain geometry:

1. Is each end on the garment? The garment is cut out of the corrected mat photo (GrabCut: the rim of
   the mat is background, the middle is garment). An end further than OFF_GARMENT_CM from it is wrong.
2. Do the lines make sense together? The body length runs square to the chest line, and the chest line
   sits at the armpits, well below the shoulder.

Anything that fails goes to a person ("check by hand"). Passing does not prove a measurement right.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Protocol

import cv2
import numpy as np

OFF_GARMENT_CM = 1.5
MAX_TILT_DEG = 15.0  # how far the body length may be from square to the chest line
MIN_ARMHOLE_SHARE = 0.25  # the chest line is at least this share of the chest width below the shoulder
WORK_PX = 300  # GrabCut runs on a copy this wide: about half a second
# A cut-out much smaller or larger than a garment means the photo could not be separated.
MIN_AREA, MAX_AREA = 0.05, 0.8


class Line(Protocol):
    name: str
    p1: tuple[float, float]  # [y, x] in 0-1000
    p2: tuple[float, float]


def garment_mask(image_bgr: np.ndarray) -> np.ndarray | None:
    """True where the garment is, on a small copy of the corrected mat photo. None if it is unclear."""
    scale = WORK_PX / image_bgr.shape[1]
    small = cv2.resize(image_bgr, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    h, w = small.shape[:2]

    def box(top: float, bottom: float, left: float, right: float) -> tuple[slice, slice]:
        return slice(int(top * h), int(bottom * h)), slice(int(left * w), int(right * w))

    mask = np.full((h, w), cv2.GC_PR_BGD, np.uint8)
    mask[box(0.15, 0.9, 0.1, 0.9)] = cv2.GC_PR_FGD
    mask[box(0.42, 0.6, 0.42, 0.58)] = cv2.GC_FGD
    for rim in (box(0, 0.015, 0, 1), box(0.985, 1, 0, 1), box(0, 1, 0, 0.015), box(0, 1, 0.985, 1)):
        mask[rim] = cv2.GC_BGD
    for rows in ((0, 0.13), (0.87, 1)):  # the printed markers
        for cols in ((0, 0.13), (0.87, 1)):
            mask[box(*rows, *cols)] = cv2.GC_BGD
    try:
        cv2.setRNGSeed(1)  # same photo, same answer
        cv2.grabCut(small, mask, None, np.zeros((1, 65)), np.zeros((1, 65)), 5, cv2.GC_INIT_WITH_MASK)
    except cv2.error:
        return None
    found = (mask == cv2.GC_FGD) | (mask == cv2.GC_PR_FGD)
    # Keep the piece in the middle: a dark tile joint or a printed marker is not the garment.
    _, labels = cv2.connectedComponents(found.astype(np.uint8))
    middle = labels[box(0.42, 0.6, 0.42, 0.58)]
    garment = labels == np.bincount(middle[middle > 0]).argmax() if (middle > 0).any() else found
    return garment if MIN_AREA < garment.mean() < MAX_AREA else None


def off_garment_cm(lines: Sequence[Line], mask: np.ndarray, width_cm: float) -> dict[str, float]:
    """For each line, how far its worst end is from the garment (0 when both ends are on it)."""
    h, w = mask.shape
    away = cv2.distanceTransform((~mask).astype(np.uint8), cv2.DIST_L2, 5) * (width_cm / w)

    def at(p: tuple[float, float]) -> float:
        return float(away[min(h - 1, int(p[0] / 1000 * h)), min(w - 1, int(p[1] / 1000 * w))])

    return {m.name: max(at(m.p1), at(m.p2)) for m in lines}


def _cm(p: tuple[float, float], width_cm: float, height_cm: float) -> np.ndarray:
    return np.array([p[1] / 1000 * width_cm, p[0] / 1000 * height_cm])


def tilt_deg(chest: Line, length: Line, width_cm: float, height_cm: float) -> float:
    """How far the body length is from square to the chest line, 0-90 degrees."""
    a = _cm(chest.p2, width_cm, height_cm) - _cm(chest.p1, width_cm, height_cm)
    b = _cm(length.p2, width_cm, height_cm) - _cm(length.p1, width_cm, height_cm)
    norm = float(np.hypot(*a) * np.hypot(*b))
    return math.degrees(math.asin(min(1.0, abs(float(a @ b)) / norm))) if norm else 90.0


def armhole_share(chest: Line, length: Line, width_cm: float, height_cm: float) -> float:
    """Distance from the shoulder end of the body length to the chest line, as a share of the chest width."""
    a, b = (_cm(p, width_cm, height_cm) for p in (chest.p1, chest.p2))
    shoulder = _cm(min(length.p1, length.p2), width_cm, height_cm)  # the higher end
    along = b - a
    width = float(np.hypot(*along))
    if not width:
        return 0.0
    off = shoulder - a
    return abs(float(along[0] * off[1] - along[1] * off[0])) / width / width


def problems(mask: np.ndarray | None, lines: Sequence[Line], width_cm: float, height_cm: float) -> dict[str, str]:
    """Name of each measurement that cannot be right -> why, in plain words. `mask` is from garment_mask."""
    found: dict[str, str] = {}
    if mask is not None:
        for name, away in off_garment_cm(lines, mask, width_cm).items():
            if away > OFF_GARMENT_CM:
                found[name] = "a point is not on the garment"
    by_name = {m.name: m for m in lines}
    chest, length = by_name.get("chest_width"), by_name.get("body_length")
    if not chest or not length:
        return found
    if (
        not {"chest_width", "body_length"} & found.keys()
        and tilt_deg(chest, length, width_cm, height_cm) > MAX_TILT_DEG
    ):
        # One of the two is slanted; from the points alone we cannot say which.
        found["chest_width"] = found["body_length"] = "the chest and length lines are not square to each other"
    if armhole_share(chest, length, width_cm, height_cm) < MIN_ARMHOLE_SHARE:
        found.setdefault("chest_width", "the line is too close to the shoulder")
    return found
