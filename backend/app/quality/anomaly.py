"""Anomaly detection trained on good pieces only (PatchCore, with light features).

Factories have thousands of good pieces and few photos of defects, so the model learns what
"normal" looks like and flags anything unlike it:

1. Each photo is resized to SIZE x SIZE and cut into overlapping PATCH x PATCH patches (STRIDE apart).
2. Each patch becomes a small feature vector: mean and spread of each colour channel, edge energy
   across and down, and where the patch is (pieces are photographed in a fixed station, so a
   plain patch where a pocket should be is unusual).
3. Training keeps a "memory bank" of normal patches, thinned with greedy k-centre (the PatchCore
   coreset) so the model stays small enough to send to a tablet.
4. A new photo's patch score is the distance to its nearest normal patch; the photo's score is
   its worst patch. The threshold is set on good photos held out from the bank.

PatchCore normally uses a pretrained CNN's features; these hand-made features need no download
and run the same way in the browser (frontend/src/modules/anomaly.ts), so a tablet can screen
pieces with no network. features() here and there must stay identical.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

import cv2
import numpy as np

SIZE = 128
PATCH = 16
STRIDE = 8
GRID = (SIZE - PATCH) // STRIDE + 1  # patches per side
POSITION_WEIGHT = 2.0  # tuned on tests/synthetic_pieces.py: lower misses a missing pocket
MAX_BANK = 1200
MIN_TRAIN = 5
FEATURE_NAMES = ("r", "g", "b", "sd_r", "sd_g", "sd_b", "edge_x", "edge_y", "row", "col")
VERSION = 1


def prepare(image_bgr: np.ndarray) -> np.ndarray:
    """Photo -> SIZE x SIZE RGB floats 0-255 (the browser does the same with a canvas)."""
    small = cv2.resize(image_bgr, (SIZE, SIZE), interpolation=cv2.INTER_AREA)
    return cv2.cvtColor(small, cv2.COLOR_BGR2RGB).astype(np.float64)


def features(rgb: np.ndarray) -> np.ndarray:
    """(GRID*GRID, len(FEATURE_NAMES)) raw features for a prepared image."""
    gray = 0.299 * rgb[:, :, 0] + 0.587 * rgb[:, :, 1] + 0.114 * rgb[:, :, 2]
    dx = np.zeros_like(gray)
    dy = np.zeros_like(gray)
    dx[:, 1:] = np.abs(gray[:, 1:] - gray[:, :-1])
    dy[1:, :] = np.abs(gray[1:, :] - gray[:-1, :])
    out = np.empty((GRID * GRID, len(FEATURE_NAMES)))
    k = 0
    for i in range(GRID):
        for j in range(GRID):
            y, x = i * STRIDE, j * STRIDE
            p = rgb[y : y + PATCH, x : x + PATCH].reshape(-1, 3)
            out[k, 0:3] = p.mean(0) / 255
            out[k, 3:6] = p.std(0) / 255
            out[k, 6] = dx[y : y + PATCH, x : x + PATCH].mean() / 255
            out[k, 7] = dy[y : y + PATCH, x : x + PATCH].mean() / 255
            out[k, 8] = i / (GRID - 1)
            out[k, 9] = j / (GRID - 1)
            k += 1
    return out


def _normalise(f: np.ndarray, mean: np.ndarray, std: np.ndarray) -> np.ndarray:
    z = (f - mean) / std
    z[:, 8:10] = f[:, 8:10] * POSITION_WEIGHT * 4  # position: fixed scale, not z-scored
    return z


def _coreset(z: np.ndarray, n: int, seed: int = 0) -> np.ndarray:
    """Greedy k-centre: pick n rows that cover all the others as tightly as possible."""
    if len(z) <= n:
        return z
    rng = np.random.default_rng(seed)
    chosen = [int(rng.integers(len(z)))]
    dist = np.linalg.norm(z - z[chosen[0]], axis=1)
    for _ in range(n - 1):
        i = int(np.argmax(dist))
        chosen.append(i)
        dist = np.minimum(dist, np.linalg.norm(z - z[i], axis=1))
    return z[chosen]


def _patch_scores(z: np.ndarray, bank: np.ndarray) -> np.ndarray:
    # ||a-b||^2 = a^2 + b^2 - 2ab, in one matrix product
    d2 = (z**2).sum(1)[:, None] + (bank**2).sum(1)[None, :] - 2 * z @ bank.T
    return np.sqrt(np.maximum(d2.min(1), 0))


@dataclass
class Model:
    style_id: str
    view: str
    mean: np.ndarray
    std: np.ndarray
    bank: np.ndarray
    threshold: float
    trained_on: int
    held_out_scores: list[float]

    def to_doc(self) -> dict[str, Any]:
        return {
            "version": VERSION,
            "style_id": self.style_id,
            "view": self.view,
            "size": SIZE,
            "patch": PATCH,
            "stride": STRIDE,
            "position_weight": POSITION_WEIGHT,
            "mean": [round(float(v), 6) for v in self.mean],
            "std": [round(float(v), 6) for v in self.std],
            # flat row-major list: Firestore has no nested arrays
            "bank": [round(float(v), 4) for v in self.bank.ravel()],
            "bank_rows": int(self.bank.shape[0]),
            "dims": int(self.bank.shape[1]),
            "threshold": round(self.threshold, 4),
            "trained_on": self.trained_on,
            "held_out_scores": [round(s, 4) for s in self.held_out_scores],
        }

    @classmethod
    def from_doc(cls, doc: dict[str, Any]) -> Model:
        dims = int(doc["dims"])
        return cls(
            style_id=doc["style_id"],
            view=doc["view"],
            mean=np.array(doc["mean"]),
            std=np.array(doc["std"]),
            bank=np.array(doc["bank"], dtype=np.float64).reshape(-1, dims),
            threshold=float(doc["threshold"]),
            trained_on=int(doc["trained_on"]),
            held_out_scores=list(doc.get("held_out_scores") or []),
        )


def train(images_bgr: list[np.ndarray], style_id: str, view: str = "front", seed: int = 0) -> Model:
    """Fit on good photos only. A fifth (at least one) is held out to set the threshold."""
    if len(images_bgr) < MIN_TRAIN:
        raise ValueError(f"Need at least {MIN_TRAIN} photos of good pieces (50+ is better)")
    feats = [features(prepare(im)) for im in images_bgr]
    rng = np.random.default_rng(seed)
    order = rng.permutation(len(feats))
    n_hold = max(1, len(feats) // 5)
    hold, fit = order[:n_hold], order[n_hold:]

    def build(idx: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        stacked = np.vstack([feats[i] for i in idx])
        mean, std = stacked.mean(0), stacked.std(0) + 1e-3
        return mean, std, _coreset(_normalise(stacked, mean, std), MAX_BANK, seed)

    mean, std, bank = build(fit)
    held = [float(_patch_scores(_normalise(feats[i], mean, std), bank).max()) for i in hold]
    # Margin over the worst good photo we held out; a single held-out photo gets a wider margin.
    threshold = max(held) * (1.25 if len(held) > 1 else 1.5)
    mean, std, bank = build(order)  # final model sees every good photo
    return Model(style_id, view, mean, std, bank, threshold, len(images_bgr), held)


@dataclass
class Result:
    score: float
    threshold: float
    flagged: bool
    heatmap: list[float]  # GRID x GRID row by row, patch score / threshold (1.0 = at the threshold)
    box: list[float] | None  # [ymin, xmin, ymax, xmax] on 0-1000, around the flagged patches

    def to_dict(self) -> dict[str, Any]:
        return {
            "score": round(self.score, 4),
            "threshold": round(self.threshold, 4),
            "flagged": self.flagged,
            "ratio": round(self.score / self.threshold, 3) if self.threshold else None,
            "heatmap": self.heatmap,  # flat: Firestore has no nested arrays
            "grid": GRID,
            "box": self.box,
        }


def score(model: Model, image_bgr: np.ndarray) -> Result:
    z = _normalise(features(prepare(image_bgr)), model.mean, model.std)
    s = _patch_scores(z, model.bank)
    grid = (s / model.threshold).reshape(GRID, GRID)
    worst = float(s.max())
    flagged = worst > model.threshold
    box = None
    if flagged:
        rows, cols = np.nonzero(grid > 1.0)
        y0, x0 = rows.min() * STRIDE, cols.min() * STRIDE
        y1, x1 = rows.max() * STRIDE + PATCH, cols.max() * STRIDE + PATCH
        box = [round(v / SIZE * 1000, 1) for v in (y0, x0, y1, x1)]
    return Result(worst, model.threshold, flagged, [round(float(v), 3) for v in grid.ravel()], box)


def crop(image_bgr: np.ndarray, box: list[float], margin: float = 0.15) -> tuple[np.ndarray, tuple[int, int, int, int]]:
    """The flagged area (plus a margin) from the full photo, for Gemini to explain, and where it was."""
    h, w = image_bgr.shape[:2]
    y0, x0, y1, x1 = (v / 1000 for v in box)
    my, mx = (y1 - y0) * margin + 0.03, (x1 - x0) * margin + 0.03
    top, left = max(0, math.floor((y0 - my) * h)), max(0, math.floor((x0 - mx) * w))
    bottom, right = min(h, math.ceil((y1 + my) * h)), min(w, math.ceil((x1 + mx) * w))
    return image_bgr[top:bottom, left:right], (top, left, bottom, right)


def box_to_full(box: list[int], where: tuple[int, int, int, int], shape: tuple[int, ...]) -> list[int]:
    """A [ymin, xmin, ymax, xmax] 0-1000 box on a crop -> the same box on the full photo."""
    if len(box) != 4:
        return box
    top, left, bottom, right = where
    h, w = shape[:2]
    ys = [round((top + v / 1000 * (bottom - top)) / h * 1000) for v in (box[0], box[2])]
    xs = [round((left + v / 1000 * (right - left)) / w * 1000) for v in (box[1], box[3])]
    return [ys[0], xs[0], ys[1], xs[1]]
