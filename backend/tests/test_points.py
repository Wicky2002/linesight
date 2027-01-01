"""Points of measure: Gemini's 0–1000 [y, x] points → centimetres on the corrected mat."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import cv2
import numpy as np
import pytest

from app.measurement.mat import DEFAULT_LAYOUT, render_mat_bgr
from app.measurement.points import (
    MEASUREMENT_NAMES,
    measure_garment,
    parse_measurements,
    points_of_measure,
    segment_cm,
)

W_CM, H_CM = DEFAULT_LAYOUT.paper_width_cm, DEFAULT_LAYOUT.paper_height_cm
# A size M polo from the seed chart (ST-1042): chest 54, length 72, sleeve 22.
POLO = {"chest_width": 54.0, "body_length": 72.0, "sleeve_length": 22.0}
POLO_L = {"chest_width": 57.0, "body_length": 74.0, "sleeve_length": 23.0}


def polo_points_cm(sizes: dict[str, float]) -> dict[str, tuple[tuple[float, float], tuple[float, float]]]:
    """Known endpoints, (x, y) in mat cm, for a polo centred on the mat."""
    cx, top = W_CM / 2, (H_CM - sizes["body_length"]) / 2
    half = sizes["chest_width"] / 2
    chest_y, shoulder_y = top + 20.0, top + 6.0
    return {
        "chest_width": ((cx - half, chest_y), (cx + half, chest_y)),
        "body_length": ((cx - 6, top), (cx - 6, top + sizes["body_length"])),
        "sleeve_length": ((cx + half - 4, shoulder_y), (cx + half - 4 + sizes["sleeve_length"], shoulder_y)),
    }


def to_norm(p_cm: tuple[float, float]) -> list[float]:
    """(x, y) cm → [y, x] on 0–1000 over the corrected mat."""
    return [p_cm[1] / H_CM * 1000, p_cm[0] / W_CM * 1000]


def fake_gemini(sizes: dict[str, float], **overrides: Any):
    truth = polo_points_cm(sizes)

    def call(_image: np.ndarray, names: Sequence[str]) -> dict[str, Any]:
        return {
            "garment_found": True,
            "measurements": [
                {
                    "name": n,
                    "p1": to_norm(truth[n][0]),
                    "p2": to_norm(truth[n][1]),
                    "confidence": overrides.get("confidence", 0.95),
                    "unclear": overrides.get("unclear", False),
                }
                for n in names
                if n not in overrides.get("skip", ())
            ],
        }

    return call


def polo_photo(sizes: dict[str, float], tilt: float = 0.06) -> np.ndarray:
    """The mat with a polo painted on it, seen from an angle like a phone photo."""
    dpi = 40
    mat = render_mat_bgr(DEFAULT_LAYOUT, dpi=dpi)
    px = mat.shape[1] / W_CM
    truth = polo_points_cm(sizes)
    (x0, y0), (x1, _) = truth["chest_width"]
    top, bottom = truth["body_length"][0][1], truth["body_length"][1][1]
    body = np.array([[x0, top], [x1, top], [x1, bottom], [x0, bottom]]) * px
    cv2.fillPoly(mat, [body.astype(np.int32)], (70, 90, 160))
    (_, sy), (cuff, _) = truth["sleeve_length"]
    for left, right in ((x1 - 1, cuff), (W_CM - cuff, x0 + 1)):
        cv2.rectangle(
            mat, (int(left * px), int(sy * px)), (int(right * px), int((sy + 11) * px)), (70, 90, 160), cv2.FILLED
        )
    h, w = mat.shape[:2]
    src = np.float32([[0, 0], [w, 0], [w, h], [0, h]])
    dst = np.float32([[w * tilt, h * tilt], [w * (1 - tilt / 2), 0], [w, h], [0, h * (1 - tilt)]])
    return cv2.warpPerspective(mat, cv2.getPerspectiveTransform(src, dst), (w, h), borderValue=(255, 255, 255))


def test_segment_cm_uses_the_mat_size() -> None:
    assert segment_cm((0, 0), (0, 1000), W_CM, H_CM) == pytest.approx(W_CM)
    assert segment_cm((0, 0), (1000, 0), W_CM, H_CM) == pytest.approx(H_CM)
    assert segment_cm((500, 200), (500, 740), W_CM, H_CM) == pytest.approx(54.0)


def test_parse_keeps_the_first_answer_per_name_and_clamps() -> None:
    raw = {
        "measurements": [
            {"name": "chest_width", "p1": [500, 230], "p2": [500, 770], "confidence": 0.9, "unclear": False},
            {"name": "chest_width", "p1": [0, 0], "p2": [0, 10], "confidence": 0.9, "unclear": False},
            {"name": "sleeve_length", "p1": [-50, 0], "p2": [1200, 0], "confidence": 0.9, "unclear": False},
            {"name": "not_asked", "p1": [0, 0], "p2": [0, 1], "confidence": 1, "unclear": False},
        ]
    }
    got = {m.name: m for m in parse_measurements(raw, MEASUREMENT_NAMES, W_CM, H_CM)}
    assert set(got) == {"chest_width", "sleeve_length"}
    assert got["chest_width"].length_cm == pytest.approx(54.0)
    assert got["sleeve_length"].p1 == (0.0, 0.0) and got["sleeve_length"].p2 == (1000.0, 0.0)


def test_full_pipeline_on_an_angled_photo_measures_within_half_a_centimetre() -> None:
    """Mat correction + Gemini points: each point within ±0.5 cm of the true size."""
    result = measure_garment(polo_photo(POLO), gemini_caller=fake_gemini(POLO))
    assert result.status == "ok", result.message
    assert result.mat.markers_found == [0, 1, 2, 3]
    got = {m.name: m.length_cm for m in result.points.measurements}
    for name, true_cm in POLO.items():
        assert got[name] == pytest.approx(true_cm, abs=0.5), name
    assert result.points.annotated_bgr is not None


def test_a_size_l_polo_fits_inside_the_mat_clear_of_the_markers() -> None:
    truth = polo_points_cm(POLO_L)
    (x0, _), (x1, _) = truth["chest_width"]
    top, bottom = truth["body_length"][0][1], truth["body_length"][1][1]
    assert 0 < top and bottom < H_CM
    s = DEFAULT_LAYOUT.marker_size_cm
    for mx, my in DEFAULT_LAYOUT.marker_origins_cm.values():
        overlaps = mx < x1 and x0 < mx + s and my < bottom and top < my + s
        assert not overlaps


def test_unclear_point_goes_to_a_hand_check() -> None:
    image = np.full((900, 1000, 3), 255, np.uint8)
    r = points_of_measure(image, 10.0, gemini_caller=fake_gemini(POLO, unclear=True))
    assert r.status == "check_by_hand"
    assert "Not sure about" in r.message


def test_missing_point_goes_to_a_hand_check() -> None:
    image = np.full((900, 1000, 3), 255, np.uint8)
    r = points_of_measure(image, 10.0, gemini_caller=fake_gemini(POLO, skip=("sleeve_length",)))
    assert r.status == "check_by_hand"
    assert r.missing == ["sleeve_length"]


def test_no_garment_and_gemini_errors_go_to_a_hand_check() -> None:
    image = np.full((900, 1000, 3), 255, np.uint8)
    empty = points_of_measure(image, 10.0, gemini_caller=lambda *_: {"garment_found": False, "measurements": []})
    assert empty.status == "check_by_hand" and "No flat garment" in empty.message

    def broken(*_: Any) -> dict:
        raise RuntimeError("quota")

    failed = points_of_measure(image, 10.0, gemini_caller=broken)
    assert failed.status == "check_by_hand" and "quota" in failed.message


def test_no_markers_means_no_gemini_call() -> None:
    called = []
    result = measure_garment(np.full((600, 800, 3), 255, np.uint8), gemini_caller=lambda *a: called.append(a))
    assert result.status == "check_by_hand"
    assert result.points is None and not called
