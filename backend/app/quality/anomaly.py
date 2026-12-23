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

A second, sharper check runs beside it (DETAIL_*): the photo at twice the size, with the darkest and
lightest small block of each patch added and no position. It finds small marks, holes and threads that
vanish at SIZE; the first check finds things in the wrong place. A piece is flagged when either one
passes its own threshold. Models trained before it existed have no `detail` and still work.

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
VERSION = 2

DETAIL_SIZE = 256
DETAIL_PATCH = 32  # same share of the photo as PATCH in SIZE, so both checks share one GRID
DETAIL_STRIDE = 16
DETAIL_BLOCK = 4
DETAIL_NAMES = ("r", "g", "b", "sd_r", "sd_g", "sd_b", "edge_x", "edge_y", "darkest", "lightest")
DETAIL_FOLDS = 4
DETAIL_FALSE_ALARMS = 0.03
MAX_FIT = 40_000  # patches the coreset picks from; more only makes training slower


def prepare(image_bgr: np.ndarray, size: int = SIZE) -> np.ndarray:
    """Photo -> size x size RGB floats 0-255 (the browser averages the same way)."""
    small = cv2.resize(image_bgr, (size, size), interpolation=cv2.INTER_AREA)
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


def detail_features(rgb: np.ndarray) -> np.ndarray:
    """(GRID*GRID, len(DETAIL_NAMES)) features of a photo prepared at DETAIL_SIZE."""
    size, patch, block = DETAIL_SIZE, DETAIL_PATCH, DETAIL_BLOCK
    gray = 0.299 * rgb[:, :, 0] + 0.587 * rgb[:, :, 1] + 0.114 * rgb[:, :, 2]
    dx = np.zeros_like(gray)
    dy = np.zeros_like(gray)
    dx[:, 1:] = np.abs(gray[:, 1:] - gray[:, :-1])
    dy[1:, :] = np.abs(gray[1:, :] - gray[:-1, :])
    at = np.arange(GRID) * DETAIL_STRIDE

    def box_mean(a: np.ndarray) -> np.ndarray:
        s = cv2.integral(a)
        lo, hi = at, at + patch
        return (s[hi][:, hi] - s[lo][:, hi] - s[hi][:, lo] + s[lo][:, lo]) / patch**2

    mean = [box_mean(rgb[:, :, c]) for c in range(3)]
    sd = [np.sqrt(np.maximum(box_mean(rgb[:, :, c] ** 2) - mean[c] ** 2, 0)) for c in range(3)]
    s = cv2.integral(gray)
    blocks = (s[block:, block:] - s[:-block, block:] - s[block:, :-block] + s[:-block, :-block]) / block**2
    inside = patch - block + 1  # blocks that fit wholly inside a patch
    w = np.lib.stride_tricks.sliding_window_view(blocks, (inside, inside))[::DETAIL_STRIDE, ::DETAIL_STRIDE]
    assert size - patch == (GRID - 1) * DETAIL_STRIDE
    columns = [*mean, *sd, box_mean(dx), box_mean(dy), w.min((2, 3)), w.max((2, 3))]
    return np.stack([c.ravel() for c in columns], 1) / 255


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
class Detail:
    """The sharper check: normal patches at DETAIL_SIZE, with its own threshold."""

    mean: np.ndarray
    std: np.ndarray
    bank: np.ndarray
    threshold: float

    def scores(self, feats: np.ndarray) -> np.ndarray:
        return _patch_scores((feats - self.mean) / self.std, self.bank)

    def to_doc(self) -> dict[str, Any]:
        return {
            "size": DETAIL_SIZE,
            "patch": DETAIL_PATCH,
            "stride": DETAIL_STRIDE,
            "block": DETAIL_BLOCK,
            "mean": [round(float(v), 6) for v in self.mean],
            "std": [round(float(v), 6) for v in self.std],
            "bank": [round(float(v), 3) for v in self.bank.ravel()],
            "bank_rows": int(self.bank.shape[0]),
            "dims": int(self.bank.shape[1]),
            "threshold": round(self.threshold, 4),
        }

    @classmethod
    def from_doc(cls, doc: dict[str, Any]) -> Detail:
        bank = np.array(doc["bank"], dtype=np.float64).reshape(-1, int(doc["dims"]))
        return cls(np.array(doc["mean"]), np.array(doc["std"]), bank, float(doc["threshold"]))


def _train_detail(images_bgr: list[np.ndarray], order: np.ndarray, seed: int) -> Detail:
    feats = [detail_features(prepare(im, DETAIL_SIZE)) for im in images_bgr]

    def fit(idx: np.ndarray) -> Detail:
        stacked = np.vstack([feats[i] for i in idx])
        mean, std = stacked.mean(0), stacked.std(0) + 1e-3
        z = (stacked - mean) / std
        if len(z) > MAX_FIT:
            z = z[np.random.default_rng(seed).choice(len(z), MAX_FIT, replace=False)]
        return Detail(mean, std, _coreset(z, MAX_BANK, seed), 0.0)

    # Every good photo is held out once, so the threshold rests on all of them, not on a fifth.
    held = []
    for k in range(DETAIL_FOLDS):
        out, rest = (
            order[k::DETAIL_FOLDS],
            np.concatenate([order[j::DETAIL_FOLDS] for j in range(DETAIL_FOLDS) if j != k]),
        )
        fold = fit(rest)
        held += [float(fold.scores(feats[i]).max()) for i in out]
    final = fit(order)
    # Not the worst photo, which one odd piece would set for all, but the level about 3 good pieces in 100
    # pass: a flagged piece only goes on to Gemini or a person, a missed defect goes to the buyer.
    # Few photos show little of what is normal, so they get a wider margin: 25% up to 20 photos, 10% at 50.
    final.threshold = float(np.quantile(held, 1 - DETAIL_FALSE_ALARMS)) * (1 + min(0.25, 5 / len(held)))
    return final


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
    detail: Detail | None = None

    def to_doc(self) -> dict[str, Any]:
        doc = {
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
        if self.detail:
            doc["detail"] = self.detail.to_doc()
        return doc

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
            detail=Detail.from_doc(doc["detail"]) if doc.get("detail") else None,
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
    detail = _train_detail(images_bgr, order, seed)
    return Model(style_id, view, mean, std, bank, threshold, len(images_bgr), held, detail)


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


def ratios(model: Model, image_bgr: np.ndarray) -> list[np.ndarray]:
    """Patch score / threshold for each check the model has: position first, then detail."""
    z = _normalise(features(prepare(image_bgr)), model.mean, model.std)
    out = [_patch_scores(z, model.bank) / model.threshold]
    if model.detail:
        sharp = model.detail.scores(detail_features(prepare(image_bgr, DETAIL_SIZE)))
        out.append(sharp / model.detail.threshold)
    return out


def score(model: Model, image_bgr: np.ndarray) -> Result:
    ratio = np.max(ratios(model, image_bgr), axis=0)  # a patch counts by whichever check finds it stranger
    grid = ratio.reshape(GRID, GRID)
    worst = float(ratio.max()) * model.threshold  # in the first check's units, so score > threshold = flagged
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
