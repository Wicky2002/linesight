"""Patch features from a small pretrained network, for the anomaly model's third check (server only).

ResNet-18 learned its features from ImageNet's everyday photos, so it already tells a cut, a thread or a metal
chip from plain cloth. We never train it: anomaly.py compares its features with those of good pieces.
The file is the network up to its third stage (weights/README.md); OpenCV runs it, so there is nothing to install.
"""

from __future__ import annotations

import logging
import threading
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np

log = logging.getLogger(__name__)

WEIGHTS = Path(__file__).parent / "weights" / "resnet18-stage3.onnx"
LAYERS = ("resnetv15_stage2_activation1", "resnetv15_stage3_activation1")
SIZE = 256
CELLS = SIZE // 8  # the features come as a CELLS x CELLS grid
DIMS = 128 + 256
_MEAN = np.array([0.485, 0.456, 0.406], np.float32)  # how the network's own training photos were scaled
_STD = np.array([0.229, 0.224, 0.225], np.float32)
_lock = threading.Lock()  # an OpenCV network holds its input between calls, so one photo at a time


@lru_cache(maxsize=1)
def _net() -> cv2.dnn.Net | None:
    try:
        return cv2.dnn.readNetFromONNX(str(WEIGHTS))
    except cv2.error as exc:  # file missing or unreadable: the other two checks carry on
        log.error("anomaly network not loaded, using the two light checks only: %s", exc)
        return None


def available() -> bool:
    return _net() is not None


def _smooth(layer: np.ndarray) -> np.ndarray:
    """Average each cell with its neighbours, so one thread of the weave does not decide."""
    return np.stack([cv2.blur(channel, (3, 3)) for channel in layer], 2)


def features(image_bgr: np.ndarray) -> np.ndarray:
    """(CELLS*CELLS, DIMS) features of a photo, row by row."""
    small = cv2.resize(image_bgr, (SIZE, SIZE), interpolation=cv2.INTER_AREA)
    rgb = cv2.cvtColor(small, cv2.COLOR_BGR2RGB).astype(np.float32) / 255
    with _lock:
        net = _net()
        net.setInput(((rgb - _MEAN) / _STD).transpose(2, 0, 1)[None])
        fine, coarse = (_smooth(out[0]) for out in net.forward(LAYERS))
    coarse = np.stack(
        [cv2.resize(coarse[:, :, k], (CELLS, CELLS), interpolation=cv2.INTER_LINEAR) for k in range(coarse.shape[2])],
        2,
    )
    return np.concatenate([fine, coarse], 2).reshape(CELLS * CELLS, DIMS)
