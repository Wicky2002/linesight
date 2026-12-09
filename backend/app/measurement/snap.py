"""Make Gemini's points precise and say how sure each measurement is.

1. Edge snapping. Gemini places a point within a few millimetres of where it should be. Every
   point of measure sits on the garment's outline (underarm, hem, shoulder...), so we look along
   the measurement line, up to SEARCH_CM either side of Gemini's point, for the strongest colour
   change, and move the point there. No clear edge (a seam inside the garment, low contrast):
   the point stays where Gemini put it.

2. Uncertainty. Each length gets an expanded uncertainty U (k=2, about 95%), from:
   - where each end is: the width of the edge it snapped to, or, unsnapped, a spread that grows
     as Gemini's confidence drops;
   - the mat correction: the markers' reprojection error, turned into centimetres.
   They are independent, so they add in quadrature. The numbers are a model, not a calibration:
   docs/results/measurement.md compares them with tape-measured garments once those exist.

A measurement whose band [value - U, value + U] crosses a tolerance limit goes to a person:
the tape cannot be told apart from a pass or a fail.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import cv2
import numpy as np

SEARCH_CM = 1.5  # how far either side of Gemini's point to look for the edge
STEP_CM = 0.05
MIN_EDGE = 18.0  # weakest colour step (0-255 units over SMOOTH_CM) that counts as the garment's edge
SMOOTH_CM = 0.2
EDGE_FLOOR_CM = 0.08  # a perfectly sharp edge still has the photo's resolution
UNSNAPPED_BASE_CM = 0.2  # spread of an unsnapped point from a confident model...
UNSNAPPED_PER_DOUBT_CM = 1.0  # ...plus this much per unit of (1 - confidence)
K = 2.0  # coverage factor: U = 2 sigma


@dataclass(frozen=True)
class Snap:
    point_px: tuple[float, float]  # (x, y) on the corrected image
    moved_cm: float
    edge_strength: float  # 0 when no edge was found
    sigma_cm: float  # standard uncertainty of this end


def _profile(image: np.ndarray, p: np.ndarray, u: np.ndarray, px_per_cm: float) -> tuple[np.ndarray, np.ndarray]:
    """Colour along the line through p (pixels) in direction u, from -SEARCH_CM to +SEARCH_CM."""
    offsets = np.arange(-SEARCH_CM, SEARCH_CM + STEP_CM / 2, STEP_CM)
    xs = (p[0] + offsets * px_per_cm * u[0]).astype(np.float32)
    ys = (p[1] + offsets * px_per_cm * u[1]).astype(np.float32)
    samples = cv2.remap(image, xs.reshape(1, -1), ys.reshape(1, -1), cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    return offsets, samples.reshape(len(offsets), -1).astype(np.float64)


def snap_point(
    image_bgr: np.ndarray,
    point_px: tuple[float, float],
    toward_px: tuple[float, float],
    px_per_cm: float,
    confidence: float,
) -> Snap:
    """Move one end of a measurement to the garment edge along the line to the other end."""
    p = np.array(point_px, dtype=np.float64)
    d = p - np.array(toward_px, dtype=np.float64)  # outward, away from the other end
    norm = float(np.hypot(*d))
    unsnapped = Snap(
        tuple(p), 0.0, 0.0, UNSNAPPED_BASE_CM + UNSNAPPED_PER_DOUBT_CM * (1 - max(0.0, min(1.0, confidence)))
    )
    if norm < 1e-6:
        return unsnapped
    u = d / norm
    offsets, colours = _profile(image_bgr, p, u, px_per_cm)
    k = max(1, int(round(SMOOTH_CM / STEP_CM)))
    kernel = np.ones(k) / k
    smooth = np.stack([np.convolve(colours[:, c], kernel, mode="same") for c in range(colours.shape[1])], axis=1)
    # Colour change over SMOOTH_CM, as one number per sample (length of the colour difference vector).
    step = np.linalg.norm(smooth[k:] - smooth[:-k], axis=1)
    centres = (offsets[k:] + offsets[:-k]) / 2
    valid = (centres > -SEARCH_CM + SMOOTH_CM) & (centres < SEARCH_CM - SMOOTH_CM)  # away from 'same'-mode edges
    if not valid.any():
        return unsnapped
    step = np.where(valid, step, 0.0)
    i = int(np.argmax(step))
    strength = float(step[i])
    if strength < MIN_EDGE or strength < 3 * float(np.median(step[valid]) + 1e-6):
        return unsnapped
    # A real outline has different colours on its two sides. A printed line or a crease is the same
    # colour either side, so it is not snapped to.
    c = centres[i]
    inner = smooth[(offsets >= c - 0.8) & (offsets <= c - 0.3)]
    outer = smooth[(offsets >= c + 0.3) & (offsets <= c + 0.8)]
    if len(inner) == 0 or len(outer) == 0 or float(np.linalg.norm(inner.mean(0) - outer.mean(0))) < MIN_EDGE:
        return unsnapped
    # Edge width: where the step falls below half its peak, either side.
    half = strength / 2
    lo, hi = i, i
    while lo > 0 and step[lo - 1] >= half:
        lo -= 1
    while hi < len(step) - 1 and step[hi + 1] >= half:
        hi += 1
    width_cm = (hi - lo + 1) * STEP_CM
    moved = float(centres[i])
    new = p + moved * px_per_cm * u
    # Treat the half-height width as a uniform spread: sigma = width / sqrt(12).
    sigma = max(EDGE_FLOOR_CM, width_cm / math.sqrt(12))
    return Snap((float(new[0]), float(new[1])), abs(moved), strength, sigma)


def mat_sigma_cm(reprojection_px: float | None, cm_per_image_px: float | None) -> float:
    """Standard uncertainty one end picks up from the mat correction."""
    if not reprojection_px or not cm_per_image_px:
        return 0.1
    return max(0.02, reprojection_px * cm_per_image_px)


def expanded(sigma_p1: float, sigma_p2: float, sigma_mat: float) -> float:
    """U (k=2) for a length between two independently located ends."""
    return round(K * math.sqrt(sigma_p1**2 + sigma_p2**2 + 2 * sigma_mat**2), 2)


def crosses_limit(value: float, target: float, tolerance: float, u: float) -> bool:
    """True when value ± U straddles target ± tolerance: the tape could say either."""
    lo, hi = value - u, value + u
    return (lo < target - tolerance < hi) or (lo < target + tolerance < hi)


def cm_per_image_px(homography: np.ndarray | None, image_shape: tuple[int, ...]) -> float | None:
    """Local scale of the image->cm homography at the image centre."""
    if homography is None:
        return None
    h, w = image_shape[:2]
    pts = np.array([[[w / 2, h / 2], [w / 2 + 1, h / 2], [w / 2, h / 2 + 1]]], dtype=np.float64)
    cm = cv2.perspectiveTransform(pts, homography)[0]
    return float((np.linalg.norm(cm[1] - cm[0]) + np.linalg.norm(cm[2] - cm[0])) / 2)
