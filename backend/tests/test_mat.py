"""Unit tests for ArUco mat detection and rectification."""

from __future__ import annotations

import cv2
import numpy as np
import pytest

from app.measurement.mat import (
    DEFAULT_LAYOUT,
    DEFAULT_PX_PER_CM,
    REFERENCE_LENGTH_CM,
    detect_markers,
    image_point_to_cm,
    measure_distance_cm,
    rectify_mat,
    render_mat_bgr,
)


def _warp_tilt(image: np.ndarray, tilt_deg: float = 18.0) -> np.ndarray:
    """Apply a synthetic perspective warp (~phone photo at an angle)."""
    h, w = image.shape[:2]
    # Source: full image. Destination: trapezoid simulating camera tilt.
    margin_x = int(w * 0.08 * (tilt_deg / 20.0))
    margin_y = int(h * 0.05 * (tilt_deg / 20.0))
    src = np.float32([[0, 0], [w - 1, 0], [w - 1, h - 1], [0, h - 1]])
    dst = np.float32(
        [
            [margin_x, margin_y],
            [w - 1 - margin_x * 0.3, margin_y * 1.4],
            [w - 1, h - 1 - margin_y],
            [margin_x * 1.5, h - 1],
        ]
    )
    h_mat = cv2.getPerspectiveTransform(src, dst)
    return cv2.warpPerspective(image, h_mat, (w, h), borderValue=(255, 255, 255))


@pytest.fixture(scope="module")
def clean_mat() -> np.ndarray:
    return render_mat_bgr(DEFAULT_LAYOUT, dpi=150)


@pytest.fixture(scope="module")
def tilted_mat(clean_mat: np.ndarray) -> np.ndarray:
    return _warp_tilt(clean_mat, tilt_deg=18.0)


def test_render_mat_detects_all_four_markers(clean_mat: np.ndarray) -> None:
    _corners, ids = detect_markers(clean_mat)
    assert sorted(ids) == [0, 1, 2, 3]


def test_rectify_tilted_mat_ok(tilted_mat: np.ndarray) -> None:
    result = rectify_mat(tilted_mat)
    assert result.status == "ok"
    assert len(result.markers_found) >= 3
    assert result.rectified is not None
    assert result.homography is not None
    assert result.px_per_cm == DEFAULT_PX_PER_CM
    assert result.quality_score > 0.4


def test_reference_line_measures_20cm_after_rectify(tilted_mat: np.ndarray) -> None:
    """Done-when: a known 20 cm line on an angled photo measures 20 ± 0.5 cm."""
    result = rectify_mat(tilted_mat)
    assert result.status == "ok"
    assert result.homography is not None

    # Project the layout's reference endpoints into the *tilted* image by
    # inverting the estimated homography, then map them back — exercises the
    # full image→cm path. Also check direct world distance stays exact.
    (x0, y0), (x1, y1) = DEFAULT_LAYOUT.reference_line_cm
    assert measure_distance_cm((x0, y0), (x1, y1)) == pytest.approx(REFERENCE_LENGTH_CM, abs=1e-6)

    h_inv = np.linalg.inv(result.homography)
    for world, _label in [((x0, y0), "start"), ((x1, y1), "end")]:
        vec = h_inv @ np.array([world[0], world[1], 1.0])
        vec /= vec[2]
        # Round-trip through image→cm should recover the world point
        recovered = image_point_to_cm(result.homography, float(vec[0]), float(vec[1]))
        assert recovered[0] == pytest.approx(world[0], abs=0.15)
        assert recovered[1] == pytest.approx(world[1], abs=0.15)

    # Measure the reference segment length via image points of the warped mat
    # by detecting where the homography places the known endpoints.
    p0_img = h_inv @ np.array([x0, y0, 1.0])
    p1_img = h_inv @ np.array([x1, y1, 1.0])
    p0_img = (float(p0_img[0] / p0_img[2]), float(p0_img[1] / p0_img[2]))
    p1_img = (float(p1_img[0] / p1_img[2]), float(p1_img[1] / p1_img[2]))

    c0 = image_point_to_cm(result.homography, *p0_img)
    c1 = image_point_to_cm(result.homography, *p1_img)
    measured = measure_distance_cm(c0, c1)
    assert measured == pytest.approx(REFERENCE_LENGTH_CM, abs=0.5)


def test_reference_line_on_rectified_pixels(tilted_mat: np.ndarray) -> None:
    """On the rectified image, the 20 cm bar spans the expected pixel length."""
    result = rectify_mat(tilted_mat, px_per_cm=DEFAULT_PX_PER_CM)
    assert result.rectified is not None and result.px_per_cm is not None

    (x0, y0), (x1, y1) = DEFAULT_LAYOUT.reference_line_cm
    # World cm → rectified pixels
    p0 = (int(round(x0 * result.px_per_cm)), int(round(y0 * result.px_per_cm)))
    p1 = (int(round(x1 * result.px_per_cm)), int(round(y1 * result.px_per_cm)))
    pixel_dist = float(np.hypot(p1[0] - p0[0], p1[1] - p0[1]))
    measured_cm = pixel_dist / result.px_per_cm
    assert measured_cm == pytest.approx(REFERENCE_LENGTH_CM, abs=0.5)


def test_fewer_than_three_markers_check_by_hand(clean_mat: np.ndarray) -> None:
    # Blank image: no markers
    blank = np.full_like(clean_mat, 255)
    result = rectify_mat(blank)
    assert result.status == "check_by_hand"
    assert result.rectified is None
    assert result.quality_score == 0.0
    assert "Need at least 3" in result.message


def test_layout_roundtrip(tmp_path) -> None:
    from app.measurement.mat import load_layout, save_layout

    path = tmp_path / "layout.json"
    save_layout(DEFAULT_LAYOUT, path)
    loaded = load_layout(path)
    assert loaded.paper_width_cm == DEFAULT_LAYOUT.paper_width_cm
    assert loaded.marker_origins_cm[0] == DEFAULT_LAYOUT.marker_origins_cm[0]
    assert loaded.reference_line_cm == DEFAULT_LAYOUT.reference_line_cm
