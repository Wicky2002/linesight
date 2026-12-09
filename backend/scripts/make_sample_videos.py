"""Make the synthetic time-study sample clips, with their exact cycle times.

Run from the repo root:
    python backend/scripts/make_sample_videos.py

Writes to samples/videos/:
- synthetic-label-attach.mp4  8 cycles of about 15 s; cycle 3 is slow (re-positioning)
- synthetic-side-seam.mp4     7 cycles of about 15 s; the clip ends part-way through an 8th
- synthetic-truth.csv         the exact start/end of every complete cycle (the "stopwatch")

A top-down workbench: a cut piece is picked from the left pile, squared up under the
presser foot, sewn (stitch line grows, needle moves), then put on the right pile. No
people, so no faces. Because the timings are generated, the clips double as a known-answer
test for the Gemini time study (#1) and the accuracy script (#5) until real clips exist.
Cycles are defined as in the Gemini prompt: each starts when the previous one ends.

The timings (and so synthetic-truth.csv) are the same on every machine. The encoded mp4
bytes depend on the OpenCV build (H.264 when it has it, MPEG-4 otherwise), so only
regenerate the clips when the scene or timings change.
"""

from __future__ import annotations

import csv
import math
import random
import sys
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "samples" / "videos"
FPS = 10
W, H = 640, 360
TABLE = (205, 222, 232)  # BGR
PILE_IN, FOOT, PILE_OUT = (110, 230), (320, 170), (540, 230)


@dataclass(frozen=True)
class Clip:
    name: str
    piece_bgr: tuple[int, int, int]
    piece_size: tuple[int, int]
    elements: tuple[tuple[str, float], ...]  # (name, mean seconds)
    cycles: int
    slow: dict[int, float]  # cycle -> slow-down factor for Align and Sew
    lead_in_s: float
    tail_partial_s: float  # seconds of an extra, unfinished cycle at the end
    seed: int


CLIPS = (
    Clip(
        name="synthetic-label-attach",
        piece_bgr=(150, 90, 40),
        piece_size=(150, 110),
        elements=(("Pick up", 3.0), ("Align", 3.8), ("Sew", 6.9), ("Aside", 1.5)),
        cycles=8,
        slow={3: 1.5},
        lead_in_s=1.5,
        tail_partial_s=0.0,
        seed=1042,
    ),
    Clip(
        name="synthetic-side-seam",
        piece_bgr=(60, 60, 170),
        piece_size=(200, 90),
        elements=(("Pick up", 2.5), ("Align", 2.0), ("Sew", 9.0), ("Aside", 1.2)),
        cycles=7,
        slow={},
        lead_in_s=0.8,
        tail_partial_s=6.0,
        seed=2050,
    ),
)


def plan(clip: Clip) -> list[list[tuple[str, float, float]]]:
    """Element (name, start_s, end_s) for every cycle, complete ones first, then the partial one."""
    rng = random.Random(clip.seed)
    t = clip.lead_in_s
    cycles = []
    for index in range(1, clip.cycles + 1):
        elements = []
        for name, mean in clip.elements:
            seconds = mean * rng.uniform(0.92, 1.08)
            if name == "Pick up":  # a cycle starts when the hands reach for the piece
                seconds += rng.uniform(0.2, 0.6)
            if name in ("Align", "Sew"):
                seconds *= clip.slow.get(index, 1.0)
            seconds = round(seconds * FPS) / FPS  # whole frames, so the truth matches the video exactly
            elements.append((name, round(t, 1), round(t + seconds, 1)))
            t += seconds
        cycles.append(elements)  # the next cycle starts as this one ends, as the prompt defines it
    if clip.tail_partial_s:
        elements, left = [], clip.tail_partial_s
        for name, mean in clip.elements:
            seconds = min(mean, left)
            elements.append((name, round(t, 1), round(t + seconds, 1)))
            t, left = t + seconds, left - seconds
            if left <= 0:
                break
        cycles.append(elements)
    return cycles


def piece_pose(name: str, progress: float) -> tuple[tuple[float, float], float]:
    """Centre and angle (degrees) of the piece during an element, progress 0..1."""
    ease = 0.5 - 0.5 * math.cos(math.pi * progress)
    if name == "Pick up":
        return _lerp(PILE_IN, (FOOT[0] - 40, FOOT[1] + 20), ease), 25 - 10 * ease
    if name == "Align":
        wiggle = 4 * math.sin(progress * 3 * math.pi) * (1 - progress)
        return _lerp((FOOT[0] - 40, FOOT[1] + 20), FOOT, ease), 15 * (1 - ease) + wiggle
    if name == "Sew":
        return (FOOT[0] + 60 * progress - 30, FOOT[1]), 0.0
    return _lerp((FOOT[0] + 30, FOOT[1]), PILE_OUT, ease), -20 * ease


def draw(clip: Clip, done: int, active: tuple[str, float] | None, frame_index: int) -> np.ndarray:
    img = np.full((H, W, 3), TABLE, dtype=np.uint8)
    cv2.rectangle(img, (250, 40), (390, 120), (90, 90, 90), -1)  # machine head
    cv2.rectangle(img, (40, 300), (180, 340), (170, 185, 195), -1)  # in-tray
    cv2.rectangle(img, (470, 300), (610, 340), (170, 185, 195), -1)  # out-tray
    pw, ph = clip.piece_size
    for k in range(4):  # the cut pieces waiting on the left
        _piece(img, (PILE_IN[0] + k, PILE_IN[1] - 2 * k), 25, clip.piece_size, clip.piece_bgr, stitched=0.0)
    for k in range(min(done, 6)):  # finished pieces on the right
        _piece(img, (PILE_OUT[0] - k, PILE_OUT[1] - 2 * k), -20, clip.piece_size, clip.piece_bgr, stitched=1.0)
    needle_y = 150
    if active:
        name, progress = active
        centre, angle = piece_pose(name, progress)
        stitched = progress if name == "Sew" else (1.0 if name == "Aside" else 0.0)
        _piece(img, centre, angle, (pw, ph), clip.piece_bgr, stitched)
        if name == "Sew":
            needle_y = 150 + (12 if frame_index % 2 else 0)
    cv2.rectangle(img, (FOOT[0] - 12, 120), (FOOT[0] + 12, 128), (60, 60, 60), -1)  # presser foot
    cv2.line(img, (FOOT[0], 120), (FOOT[0], needle_y), (20, 20, 20), 3)  # needle
    return img


def _piece(img, centre, angle, size, colour, stitched: float) -> None:
    box = cv2.boxPoints(((float(centre[0]), float(centre[1])), (float(size[0]), float(size[1])), float(angle)))
    cv2.fillPoly(img, [box.astype(np.int32)], colour)
    cv2.polylines(img, [box.astype(np.int32)], True, (40, 40, 40), 1)
    if stitched > 0:  # stitch line along the top edge
        a, b = box[1], box[2]
        start = a + (box[0] - a) * 0.12  # a little in from the edge
        end = start + (b - a) * stitched
        cv2.line(img, tuple(int(v) for v in start), tuple(int(v) for v in end), (250, 250, 250), 2)


def _lerp(a, b, t):
    return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)


def render(clip: Clip, path: Path) -> list[list[tuple[str, float, float]]]:
    cycles = plan(clip)
    end_s = cycles[-1][-1][2] + (0.0 if clip.tail_partial_s else 1.0)
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"avc1"), FPS, (W, H))
    if not writer.isOpened():  # OpenCV builds without H.264
        writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), FPS, (W, H))
    flat = [(c, name, start, end) for c, elements in enumerate(cycles) for name, start, end in elements]
    for frame_index in range(int(round(end_s * FPS))):
        t = frame_index / FPS
        active, done = None, sum(1 for elements in cycles[: clip.cycles] if elements[-1][2] <= t)
        for _, name, start, end in flat:
            if start <= t < end:
                active = (name, (t - start) / (end - start))
                break
        writer.write(draw(clip, done, active, frame_index))
    writer.release()
    return cycles


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    rows = []
    for clip in CLIPS:
        path = OUT / f"{clip.name}.mp4"
        cycles = render(clip, path)
        complete = cycles[: clip.cycles]
        for index, elements in enumerate(complete, start=1):
            rows.append([path.name, index, elements[0][1], elements[-1][2]])
        seconds = [e[-1][2] - e[0][1] for e in complete]
        print(f"{path.relative_to(ROOT)}: {len(complete)} cycles, mean {sum(seconds) / len(seconds):.1f}s")
    truth = OUT / "synthetic-truth.csv"
    with truth.open("w", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(["video", "cycle", "start_s", "end_s"])
        writer.writerows(rows)
    print(f"{truth.relative_to(ROOT)}: {len(rows)} cycles")
    return 0


if __name__ == "__main__":
    sys.exit(main())
