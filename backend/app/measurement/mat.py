"""ArUco measuring mat: detection, perspective rectification, px → cm scale.

Four DICT_4X4_50 markers at known positions turn a phone photo into a top-down
ruler. Fewer than three markers → status ``check_by_hand``.

The default mat is four A4 sheets, one marker each, taped at the corners of a
100 × 90 cm rectangle on the table (``samples/mat/mat.pdf``). A flat garment fits inside
it (a size L polo is about 57 × 74 cm), and the photo is corrected to the whole
rectangle, not just one sheet. "paper" in the field names below means that rectangle.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Literal

import cv2
import numpy as np

from app.config import settings

Status = Literal["ok", "check_by_hand"]

ARUCO_DICT_NAME = "DICT_4X4_50"
MIN_MARKERS = 3
# 10 px per cm: 1 px = 1 mm on the corrected image (1000 × 900 px for the default mat).
DEFAULT_PX_PER_CM = 10.0
REFERENCE_LENGTH_CM = 20.0
A4_WIDTH_CM, A4_HEIGHT_CM = 21.0, 29.7


@dataclass(frozen=True)
class MatLayout:
    """Physical layout of the printable mat (centimetres, origin at top-left)."""

    paper_width_cm: float
    paper_height_cm: float
    marker_size_cm: float
    marker_ids: tuple[int, ...]
    # marker id → top-left corner of the marker in paper centimetres
    marker_origins_cm: dict[int, tuple[float, float]]
    # endpoints of the printed 20 cm reference line (for calibration checks)
    reference_line_cm: tuple[tuple[float, float], tuple[float, float]]

    def marker_corners_cm(self, marker_id: int) -> np.ndarray:
        """Return (4, 2) world corners in OpenCV ArUco order: TL, TR, BR, BL."""
        x, y = self.marker_origins_cm[marker_id]
        s = self.marker_size_cm
        return np.array(
            [
                [x, y],
                [x + s, y],
                [x + s, y + s],
                [x, y + s],
            ],
            dtype=np.float64,
        )

    def to_json_dict(self) -> dict:
        data = asdict(self)
        data["aruco_dict"] = ARUCO_DICT_NAME
        data["marker_origins_cm"] = {str(k): list(v) for k, v in self.marker_origins_cm.items()}
        data["reference_line_cm"] = [list(p) for p in self.reference_line_cm]
        data["marker_ids"] = list(self.marker_ids)
        return data

    @classmethod
    def from_json_dict(cls, data: dict) -> MatLayout:
        origins = {int(k): (float(v[0]), float(v[1])) for k, v in data["marker_origins_cm"].items()}
        ref = data["reference_line_cm"]
        return cls(
            paper_width_cm=float(data["paper_width_cm"]),
            paper_height_cm=float(data["paper_height_cm"]),
            marker_size_cm=float(data["marker_size_cm"]),
            marker_ids=tuple(int(i) for i in data["marker_ids"]),
            marker_origins_cm=origins,
            reference_line_cm=((float(ref[0][0]), float(ref[0][1])), (float(ref[1][0]), float(ref[1][1]))),
        )


def _a3_landscape_layout() -> MatLayout:
    """A3 landscape mat with 4 cm markers and a centred 20 cm reference line."""
    paper_w, paper_h = 42.0, 29.7
    marker = 4.0
    margin = 1.5
    origins = {
        0: (margin, margin),  # top-left
        1: (paper_w - margin - marker, margin),  # top-right
        2: (paper_w - margin - marker, paper_h - margin - marker),  # bottom-right
        3: (margin, paper_h - margin - marker),  # bottom-left
    }
    # Horizontal 20 cm bar between the top markers, just below them.
    ref_y = margin + marker + 1.0
    ref_x0 = (paper_w - REFERENCE_LENGTH_CM) / 2.0
    ref_x1 = ref_x0 + REFERENCE_LENGTH_CM
    return MatLayout(
        paper_width_cm=paper_w,
        paper_height_cm=paper_h,
        marker_size_cm=marker,
        marker_ids=(0, 1, 2, 3),
        marker_origins_cm=origins,
        reference_line_cm=((ref_x0, ref_y), (ref_x1, ref_y)),
    )


def _corner_sheets_layout(width_cm: float = 100.0, height_cm: float = 90.0, marker: float = 12.0) -> MatLayout:
    """Four A4 portrait sheets at the corners of a width × height rectangle, one 12 cm marker each.

    Each marker sits 1 cm in from its sheet's outer corner. The 20 cm reference line is
    printed on the top-left sheet, under its marker. The outer edges of the black squares are
    width - 2 by height - 2 cm apart, whatever size the markers printed at.
    """
    inset = 1.0
    origins = {
        0: (inset, inset),  # top-left sheet
        1: (width_cm - inset - marker, inset),  # top-right sheet
        2: (width_cm - inset - marker, height_cm - inset - marker),  # bottom-right sheet
        3: (inset, height_cm - inset - marker),  # bottom-left sheet
    }
    ref_y = inset + marker + 3.0
    ref_x0 = (A4_WIDTH_CM - REFERENCE_LENGTH_CM) / 2.0
    return MatLayout(
        paper_width_cm=width_cm,
        paper_height_cm=height_cm,
        marker_size_cm=marker,
        marker_ids=(0, 1, 2, 3),
        marker_origins_cm=origins,
        reference_line_cm=((ref_x0, ref_y), (ref_x0 + REFERENCE_LENGTH_CM, ref_y)),
    )


# The single A3 sheet from the first version: too small for a whole garment, kept for small parts.
A3_LAYOUT = _a3_landscape_layout()
DEFAULT_LAYOUT = _corner_sheets_layout(marker=settings.mat_marker_cm)


def sheet_regions_cm(layout: MatLayout = DEFAULT_LAYOUT) -> dict[int, tuple[float, float, float, float]]:
    """marker id → (x0, y0, x1, y1) of the A4 sheet that carries it, in mat centimetres."""
    w, h = layout.paper_width_cm, layout.paper_height_cm
    return {
        0: (0.0, 0.0, A4_WIDTH_CM, A4_HEIGHT_CM),
        1: (w - A4_WIDTH_CM, 0.0, w, A4_HEIGHT_CM),
        2: (w - A4_WIDTH_CM, h - A4_HEIGHT_CM, w, h),
        3: (0.0, h - A4_HEIGHT_CM, A4_WIDTH_CM, h),
    }


@dataclass
class RectifyResult:
    status: Status
    markers_found: list[int]
    quality_score: float
    px_per_cm: float | None
    rectified: np.ndarray | None
    # 3×3 homography: image pixel → paper centimetres
    homography: np.ndarray | None
    message: str
    reprojection_px: float | None = None  # mean marker corner error after the fit


def _aruco_dictionary() -> cv2.aruco.Dictionary:
    return cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)


def detect_markers(image: np.ndarray) -> tuple[list[np.ndarray], list[int]]:
    """Detect DICT_4X4_50 markers. Returns (corners_list, ids)."""
    if image.ndim == 3:
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    else:
        gray = image

    dictionary = _aruco_dictionary()
    params = cv2.aruco.DetectorParameters()
    # Helpful for phone photos of printed mats
    params.cornerRefinementMethod = cv2.aruco.CORNER_REFINE_SUBPIX

    if hasattr(cv2.aruco, "ArucoDetector"):
        detector = cv2.aruco.ArucoDetector(dictionary, params)
        corners, ids, _rejected = detector.detectMarkers(gray)
    else:  # pragma: no cover - older OpenCV
        corners, ids, _rejected = cv2.aruco.detectMarkers(gray, dictionary, parameters=params)

    if ids is None or len(ids) == 0:
        return [], []

    found_corners = [c.reshape(4, 2).astype(np.float64) for c in corners]
    found_ids = [int(i) for i in ids.flatten()]
    return found_corners, found_ids


def _generate_marker_image(marker_id: int, side_px: int) -> np.ndarray:
    dictionary = _aruco_dictionary()
    if hasattr(cv2.aruco, "generateImageMarker"):
        return cv2.aruco.generateImageMarker(dictionary, marker_id, side_px)
    return cv2.aruco.drawMarker(dictionary, marker_id, side_px)  # pragma: no cover


def render_mat_bgr(layout: MatLayout = DEFAULT_LAYOUT, dpi: int = 150) -> np.ndarray:
    """Render a clean top-down BGR image of the mat (white paper, black markers)."""
    px_per_cm = dpi / 2.54
    width = int(round(layout.paper_width_cm * px_per_cm))
    height = int(round(layout.paper_height_cm * px_per_cm))
    img = np.full((height, width, 3), 255, dtype=np.uint8)

    marker_px = max(8, int(round(layout.marker_size_cm * px_per_cm)))
    for marker_id, (ox, oy) in layout.marker_origins_cm.items():
        marker = _generate_marker_image(marker_id, marker_px)
        marker_bgr = cv2.cvtColor(marker, cv2.COLOR_GRAY2BGR)
        x0 = int(round(ox * px_per_cm))
        y0 = int(round(oy * px_per_cm))
        x1, y1 = x0 + marker_px, y0 + marker_px
        # Clip in case of rounding at the edge
        x1 = min(x1, width)
        y1 = min(y1, height)
        img[y0:y1, x0:x1] = marker_bgr[: y1 - y0, : x1 - x0]

    (x0_cm, y0_cm), (x1_cm, y1_cm) = layout.reference_line_cm
    p0 = (int(round(x0_cm * px_per_cm)), int(round(y0_cm * px_per_cm)))
    p1 = (int(round(x1_cm * px_per_cm)), int(round(y1_cm * px_per_cm)))
    cv2.line(img, p0, p1, (0, 0, 0), max(1, int(round(px_per_cm * 0.08))))
    # End ticks
    tick = max(2, int(round(px_per_cm * 0.4)))
    cv2.line(img, (p0[0], p0[1] - tick), (p0[0], p0[1] + tick), (0, 0, 0), max(1, tick // 4))
    cv2.line(img, (p1[0], p1[1] - tick), (p1[0], p1[1] + tick), (0, 0, 0), max(1, tick // 4))
    label = f"{REFERENCE_LENGTH_CM:.0f} cm"
    cv2.putText(
        img,
        label,
        (p0[0], p0[1] - tick - 4),
        cv2.FONT_HERSHEY_SIMPLEX,
        max(0.4, px_per_cm * 0.12),
        (0, 0, 0),
        max(1, int(round(px_per_cm * 0.06))),
        cv2.LINE_AA,
    )
    return img


def _reprojection_error_px(
    image_pts: np.ndarray,
    world_pts: np.ndarray,
    homography: np.ndarray,
) -> float:
    """Mean distance (px) between image points and H⁻¹ · world points."""
    h_inv = np.linalg.inv(homography)
    world_h = np.hstack([world_pts, np.ones((len(world_pts), 1))])
    projected = (h_inv @ world_h.T).T
    projected = projected[:, :2] / projected[:, 2:3]
    return float(np.mean(np.linalg.norm(projected - image_pts, axis=1)))


def _marker_area_ratio(corners_list: list[np.ndarray]) -> float:
    areas = [float(cv2.contourArea(c.astype(np.float32))) for c in corners_list]
    areas = [a for a in areas if a > 1.0]
    if len(areas) < 2:
        return 1.0
    return max(areas) / min(areas)


def _quality_score(n_markers: int, reproj_err: float, area_ratio: float) -> float:
    if n_markers >= 4:
        score = 0.7
    elif n_markers == 3:
        score = 0.45
    else:
        return 0.0

    if reproj_err < 2.0:
        score += 0.2
    elif reproj_err < 5.0:
        score += 0.1

    # ~20° perspective keeps marker area ratios modest; a steep angle makes far markers much smaller
    if area_ratio <= 1.35:
        score += 0.1
    elif area_ratio > 2.2:
        score -= 0.15

    return float(max(0.0, min(1.0, score)))


def rectify_mat(
    image: np.ndarray,
    layout: MatLayout = DEFAULT_LAYOUT,
    px_per_cm: float = DEFAULT_PX_PER_CM,
) -> RectifyResult:
    """Detect markers, estimate homography, and warp to a top-down mat view."""
    corners_list, ids = detect_markers(image)
    known = set(layout.marker_ids)
    paired: list[tuple[int, np.ndarray]] = [(i, c) for i, c in zip(ids, corners_list, strict=True) if i in known]
    found_ids = sorted({i for i, _ in paired})

    if len(paired) < MIN_MARKERS:
        return RectifyResult(
            status="check_by_hand",
            markers_found=found_ids,
            quality_score=0.0,
            px_per_cm=None,
            rectified=None,
            homography=None,
            message=f"Need at least {MIN_MARKERS} markers; found {len(paired)}",
        )

    image_pts: list[np.ndarray] = []
    world_pts: list[np.ndarray] = []
    used_corners: list[np.ndarray] = []
    for marker_id, corners in paired:
        image_pts.append(corners)
        world_pts.append(layout.marker_corners_cm(marker_id))
        used_corners.append(corners)

    image_arr = np.vstack(image_pts)
    world_arr = np.vstack(world_pts)
    homography, _mask = cv2.findHomography(image_arr, world_arr, method=cv2.RANSAC, ransacReprojThreshold=3.0)
    if homography is None:
        return RectifyResult(
            status="check_by_hand",
            markers_found=found_ids,
            quality_score=0.0,
            px_per_cm=None,
            rectified=None,
            homography=None,
            message="Homography estimation failed",
        )

    reproj = _reprojection_error_px(image_arr, world_arr, homography)
    area_ratio = _marker_area_ratio(used_corners)
    score = _quality_score(len(paired), reproj, area_ratio)

    # image px → rectified px  (world_cm * px_per_cm)
    scale = np.array([[px_per_cm, 0.0, 0.0], [0.0, px_per_cm, 0.0], [0.0, 0.0, 1.0]], dtype=np.float64)
    h_warp = scale @ homography
    out_w = int(round(layout.paper_width_cm * px_per_cm))
    out_h = int(round(layout.paper_height_cm * px_per_cm))
    rectified = cv2.warpPerspective(image, h_warp, (out_w, out_h))

    return RectifyResult(
        status="ok",
        markers_found=found_ids,
        quality_score=score,
        px_per_cm=px_per_cm,
        rectified=rectified,
        homography=homography,
        message=f"Rectified with {len(paired)} markers (reproj {reproj:.2f}px, area ratio {area_ratio:.2f})",
        reprojection_px=reproj,
    )


def measure_distance_cm(
    p1_cm: tuple[float, float],
    p2_cm: tuple[float, float],
) -> float:
    """Euclidean distance between two paper-plane points in centimetres."""
    return float(np.hypot(p2_cm[0] - p1_cm[0], p2_cm[1] - p1_cm[1]))


def image_point_to_cm(homography: np.ndarray, x: float, y: float) -> tuple[float, float]:
    """Map a single image pixel through the image→cm homography."""
    vec = homography @ np.array([x, y, 1.0], dtype=np.float64)
    vec /= vec[2]
    return float(vec[0]), float(vec[1])


def load_layout(path: Path | str) -> MatLayout:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return MatLayout.from_json_dict(data)


def save_layout(layout: MatLayout, path: Path | str) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(layout.to_json_dict(), indent=2) + "\n", encoding="utf-8")
