"""Synthetic photos of a polo front panel on a fixed inspection station: good ones vary in light,
position and fabric grain; bad ones add a stain, a hole or a missing pocket."""

from __future__ import annotations

import cv2
import numpy as np


def piece(seed: int, defect: str | None = None, size: int = 480) -> np.ndarray:
    rng = np.random.default_rng(seed)
    img = np.full((size, size, 3), 235, np.uint8)  # table
    fabric = np.array([150, 95, 40]) * rng.uniform(0.94, 1.06)  # navy-ish, BGR
    dx, dy = rng.integers(-8, 9, 2)
    x0, y0, x1, y1 = 70 + dx, 50 + dy, 410 + dx, 440 + dy
    cv2.rectangle(img, (int(x0), int(y0)), (int(x1), int(y1)), fabric.tolist(), -1)
    noise = rng.normal(0, 4, img.shape)
    img = np.clip(img + noise * (img < 200), 0, 255).astype(np.uint8)  # grain on the fabric only
    cv2.line(img, (int(x0) + 6, int(y0)), (int(x0) + 6, int(y1)), (fabric * 0.8).tolist(), 1)  # side seam
    if defect != "missing_pocket":  # chest pocket with its stitching
        px, py = int(x0) + 210, int(y0) + 60
        cv2.rectangle(img, (px, py), (px + 70, py + 80), (fabric * 0.88).tolist(), -1)
        cv2.rectangle(img, (px, py), (px + 70, py + 80), (220, 220, 220), 1)
    if defect == "stain":
        cv2.circle(img, (int(x0) + 110, int(y0) + 250), 14, (60, 110, 150), -1)  # brown-orange
    if defect == "hole":
        cv2.circle(img, (int(x0) + 150, int(y0) + 300), 9, (235, 235, 235), -1)
    light = rng.uniform(0.95, 1.05)
    return np.clip(img * light, 0, 255).astype(np.uint8)
