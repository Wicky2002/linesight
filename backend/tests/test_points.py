"""Tests for Gemini points-of-measure → centimetres."""

from __future__ import annotations

from typing import Any

import cv2
import numpy as np
import pytest

from app.measurement.mat import DEFAULT_LAYOUT, DEFAULT_PX_PER_CM, render_mat_bgr
from app.measurement.points import (
    MEASUREMENT_NAMES,
    annotate_measurements,
    measure_garment,
    points_of_measure,
    px_to_cm,
)

# Sized to fit between the four A3 corner markers (inner span ~31 × 18 cm).
SHIRT_CHEST_CM = 26.0
SHIRT_LENGTH_CM = 16.0
SHIRT_SLEEVE_CM = 6.0
SHIRT_HEM_CM = 28.0


def _draw_tshirt(mat_bgr: np.ndarray, px_per_cm: float) -> dict[str, tuple[tuple[float, float], tuple[float, float]]]:
    """Paint a simple T-shirt and return known measurement endpoints in pixels."""
    chest_cm, length_cm, sleeve_cm, hem_cm = (
        SHIRT_CHEST_CM,
        SHIRT_LENGTH_CM,
        SHIRT_SLEEVE_CM,
        SHIRT_HEM_CM,
    )
    cx = DEFAULT_LAYOUT.paper_width_cm / 2.0
    top = 8.0  # cm from paper top (below the 20 cm reference bar)

    chest_y = top + 5.0
    hem_y = top + length_cm
    neck_y = top
    shoulder_y = top + 3.0

    def xy(x_cm: float, y_cm: float) -> tuple[float, float]:
        return (x_cm * px_per_cm, y_cm * px_per_cm)

    chest = (xy(cx - chest_cm / 2, chest_y), xy(cx + chest_cm / 2, chest_y))
    body = (xy(cx, neck_y), xy(cx, hem_y))
    sleeve = (xy(cx + chest_cm / 2, shoulder_y), xy(cx + chest_cm / 2 + sleeve_cm, shoulder_y))
    hem = (xy(cx - hem_cm / 2, hem_y), xy(cx + hem_cm / 2, hem_y))

    # Filled polygon approximating a T-shirt body + sleeves (keeps corner markers clear)
    pts = np.array(
        [
            xy(cx - 4, neck_y),
            xy(cx + 4, neck_y),
            xy(cx + chest_cm / 2, shoulder_y),
            xy(cx + chest_cm / 2 + sleeve_cm, shoulder_y),
            xy(cx + chest_cm / 2 + sleeve_cm, shoulder_y + 3),
            xy(cx + chest_cm / 2, chest_y),
            xy(cx + hem_cm / 2, hem_y),
            xy(cx - hem_cm / 2, hem_y),
            xy(cx - chest_cm / 2, chest_y),
            xy(cx - chest_cm / 2 - sleeve_cm, shoulder_y + 3),
            xy(cx - chest_cm / 2 - sleeve_cm, shoulder_y),
            xy(cx - chest_cm / 2, shoulder_y),
        ],
        dtype=np.int32,
    )
    cv2.fillPoly(mat_bgr, [pts], (70, 90, 160))

    return {
        "chest": chest,
        "body_length": body,
        "sleeve": sleeve,
        "hem": hem,
    }


def _gemini_from_truth(
    truth: dict[str, tuple[tuple[float, float], tuple[float, float]]],
    *,
    confidence: float = 0.95,
    unclear: bool = False,
) -> dict[str, Any]:
    return {
        "measurements": [
            {
                "name": name,
                "p1": {"x": p1[0], "y": p1[1]},
                "p2": {"x": p2[0], "y": p2[1]},
                "confidence": confidence,
                "unclear": unclear,
            }
            for name, (p1, p2) in truth.items()
        ],
        "notes": "synthetic",
    }


@pytest.fixture
def shirt_scene() -> tuple[np.ndarray, float, dict]:
    px = DEFAULT_PX_PER_CM
    mat = render_mat_bgr(DEFAULT_LAYOUT, dpi=int(round(px * 2.54)))
    # render_mat_bgr uses dpi; align px_per_cm with that image
    px_per_cm = mat.shape[1] / DEFAULT_LAYOUT.paper_width_cm
    truth = _draw_tshirt(mat, px_per_cm)
    return mat, px_per_cm, truth


def test_px_to_cm() -> None:
    assert px_to_cm(100.0, 20.0) == pytest.approx(5.0)


def test_points_of_measure_returns_four_cm_and_annotation(shirt_scene) -> None:
    image, px_per_cm, truth = shirt_scene
    raw = _gemini_from_truth(truth)

    result = points_of_measure(image, px_per_cm, gemini_caller=lambda _img: raw)

    assert result.status == "ok"
    assert [m.name for m in result.measurements] == list(MEASUREMENT_NAMES)
    assert result.annotated_bgr is not None
    assert result.annotated_bgr.shape == image.shape

    by_name = {m.name: m for m in result.measurements}
    assert by_name["chest"].length_cm == pytest.approx(SHIRT_CHEST_CM, abs=0.3)
    assert by_name["body_length"].length_cm == pytest.approx(SHIRT_LENGTH_CM, abs=0.3)
    assert by_name["sleeve"].length_cm == pytest.approx(SHIRT_SLEEVE_CM, abs=0.3)
    assert by_name["hem"].length_cm == pytest.approx(SHIRT_HEM_CM, abs=0.3)
    assert all(m.status == "ok" for m in result.measurements)


def test_unclear_measurement_check_by_hand(shirt_scene) -> None:
    image, px_per_cm, truth = shirt_scene
    raw = _gemini_from_truth(truth, confidence=0.2, unclear=True)
    result = points_of_measure(image, px_per_cm, gemini_caller=lambda _img: raw)
    assert result.status == "check_by_hand"
    assert all(m.status == "check_by_hand" for m in result.measurements)
    assert result.annotated_bgr is not None


def test_missing_measurement_check_by_hand(shirt_scene) -> None:
    image, px_per_cm, truth = shirt_scene
    raw = _gemini_from_truth({k: v for k, v in truth.items() if k != "sleeve"})
    result = points_of_measure(image, px_per_cm, gemini_caller=lambda _img: raw)
    assert result.status == "check_by_hand"
    assert "sleeve" in result.message


def test_annotate_draws_lines(shirt_scene) -> None:
    image, px_per_cm, truth = shirt_scene
    raw = _gemini_from_truth(truth)
    result = points_of_measure(image, px_per_cm, gemini_caller=lambda _img: raw)
    assert result.annotated_bgr is not None
    # Annotation should change some pixels vs the input
    assert not np.array_equal(result.annotated_bgr, image)
    # Re-annotate is stable
    again = annotate_measurements(image, result.measurements)
    assert again.shape == image.shape


def test_measure_garment_pipeline(shirt_scene) -> None:
    image, _px, _truth = shirt_scene

    def caller(rectified: np.ndarray) -> dict[str, Any]:
        # Points must be in the *rectified* pixel space (may differ from input dpi)
        px = rectified.shape[1] / DEFAULT_LAYOUT.paper_width_cm
        scene = rectified.copy()
        truth = _draw_tshirt(scene, px)
        return _gemini_from_truth(truth)

    result = measure_garment(image, gemini_caller=caller)
    assert result.mat.status == "ok"
    assert result.points is not None
    assert result.status == "ok"
    assert len(result.points.measurements) == 4
    assert result.points.annotated_bgr is not None
    by_name = {m.name: m for m in result.points.measurements}
    assert by_name["chest"].length_cm == pytest.approx(SHIRT_CHEST_CM, abs=0.5)
