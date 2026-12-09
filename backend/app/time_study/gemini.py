"""Gemini video time study (issue #1): one video of one operation in, timed cycles out.

    timing = analyze_video(Path("samples/videos/synthetic-label-attach.mp4"), operation="Label attach")
    timing.cycles[0].duration_s, timing.check_by_hand, timing.reasons

Flow: read the clip length locally (OpenCV) → upload with the Files API → wait until the
file is ACTIVE → one `generate_content` call with `response_json_schema` and
`temperature=0` → delete the uploaded file (always, also on errors: we promise that
videos are not kept) → clean the answer up in plain Python (`parse_timing`).

Gemini's answer is never trusted blindly. `parse_timing` sorts and renumbers the cycles,
keeps them inside the clip, makes sure no two cycles (or two work elements) overlap,
leaves out the partial cycles a clip naturally starts or ends with, and asks for a check
by hand when confidence is low, a cycle in the middle looks cut off, or a gap between
cycles is long enough to hide a missed cycle.

Sampling rate (`VideoMetadata(fps=...)`, `TIME_STUDY_FPS`, default 2):
- 1 fps: cheapest (about 300 tokens a second of video), but boundaries are only good to
  about ±1 s and short elements such as "aside" (≈1.5 s) are easily missed.
- 2 fps: boundaries to about ±0.5 s, every element of a 15 s cycle is visible. Default.
- 5 fps: sharpest boundaries, 2.5× the tokens and latency of 2 fps; worth it for very
  short cycles (under ~5 s).
The accuracy script (#5) measures this on the sample clips.
"""

from __future__ import annotations

import itertools
import json
import logging
import math
import statistics
import time
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Any

from app.config import settings

log = logging.getLogger(__name__)

# Fixed vocabulary, so elements can be compared across cycles and studies.
ELEMENTS = ("Pick up", "Align", "Sew", "Aside", "Other")

MIN_FPS = 0.1
MAX_FPS = 10.0
# Two cycles that overlap by more than this did not just disagree on a boundary.
OVERLAP_TOLERANCE_S = 0.5
# A cycle starting or ending this close to the clip's edge is treated as cut off by the clip.
EDGE_TOLERANCE_S = 0.5
# A gap between cycles longer than this share of the median cycle may hide a missed cycle.
MAX_GAP_SHARE = 0.5
# A cycle this many times the median may be two cycles counted as one.
MERGED_SHARE = 1.7
# A cycle touching the clip's edge and shorter than this share of the median was cut off.
SHORT_EDGE_SHARE = 0.75
UPLOAD_TIMEOUT_S = 300.0
UPLOAD_POLL_S = 2.0

SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "cycles": {
            "type": "array",
            "description": "Every cycle in the video, in time order.",
            "items": {
                "type": "object",
                "properties": {
                    "index": {"type": "integer", "description": "1 for the first cycle, then 2, 3, ..."},
                    "start_s": {"type": "number", "description": "Seconds from the start of the video."},
                    "end_s": {"type": "number", "description": "Seconds from the start of the video."},
                    "complete": {
                        "type": "boolean",
                        "description": "false if the video starts or ends part-way through this cycle, "
                        "or the cycle was interrupted.",
                    },
                    "work_elements": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "name": {"type": "string", "enum": list(ELEMENTS)},
                                "start_s": {"type": "number"},
                                "end_s": {"type": "number"},
                            },
                            "required": ["name", "start_s", "end_s"],
                        },
                    },
                },
                "required": ["index", "start_s", "end_s", "complete", "work_elements"],
            },
        },
        "confidence": {
            "type": "number",
            "minimum": 0,
            "maximum": 1,
            "description": "How sure you are of the cycle boundaries overall, from 0 to 1.",
        },
        "notes": {"type": "string", "description": "One or two plain sentences for the engineer."},
    },
    "required": ["cycles", "confidence", "notes"],
}

SYSTEM = """\
You are an industrial engineer doing a time study in a garment factory. You watch a video
of one sewing operator doing one operation over and over, and you time every cycle.

A cycle is one complete repeat of the operation: it starts when the operator's hands reach
for the next piece and ends when that piece has been put aside, just before the hands reach
for the next one. Consecutive cycles therefore touch or nearly touch; they never overlap.

Split every cycle into work elements, in order, using only these names:
- "Pick up": reaching for and picking up the piece (and any part, such as a label)
- "Align": positioning and aligning the piece under the needle
- "Sew": the machine is sewing
- "Aside": removing the piece and putting it on the done pile
- "Other": anything else inside the cycle (re-positioning, trimming, a short interruption)

Rules:
- Give times in seconds from the start of the video, to one decimal place.
- List cycles in time order. Do not skip any cycle, and do not merge two cycles.
- Mark a cycle complete=false if the video starts or ends part-way through it, or the
  operator stopped in the middle of it. Still list it.
- confidence is how sure you are of the cycle boundaries overall, from 0 to 1. Use a low
  value if the view is blocked, the video is dark or blurry, or the motion is unclear.
- notes: one or two plain sentences an engineer would want to know, such as an interruption
  or a cycle that was much slower than the others. Never describe or identify the operator.
"""


class TimeStudyError(RuntimeError):
    """The video could not be timed: no key, unreadable video, upload or Gemini failure, bad answer."""


@dataclass(frozen=True)
class WorkElement:
    name: str
    start_s: float
    end_s: float

    @property
    def duration_s(self) -> float:
        return self.end_s - self.start_s


@dataclass(frozen=True)
class Cycle:
    index: int
    start_s: float
    end_s: float
    complete: bool
    elements: tuple[WorkElement, ...]

    @property
    def duration_s(self) -> float:
        return self.end_s - self.start_s


@dataclass(frozen=True)
class ParsedTiming:
    cycles: tuple[Cycle, ...]
    confidence: float
    notes: str
    check_by_hand: bool
    reasons: tuple[str, ...]


@dataclass(frozen=True)
class VideoTiming(ParsedTiming):
    model: str
    fps: float
    video_seconds: float
    elapsed_s: float  # upload + processing + Gemini, wall clock
    video_deleted: bool


def analyze_video(
    path: Path,
    *,
    operation: str | None = None,
    fps: float | None = None,
    model: str | None = None,
    client: Any = None,
) -> VideoTiming:
    """Time every cycle in a video. Raises TimeStudyError if it cannot."""
    fps = settings.time_study_fps if fps is None else fps
    if not MIN_FPS <= fps <= MAX_FPS:
        raise TimeStudyError(f"fps must be between {MIN_FPS} and {MAX_FPS}, not {fps}")
    model = model or settings.gemini_model
    video_seconds = video_duration_s(path)
    client = client or _default_client()

    from google.genai import types

    started = time.perf_counter()
    uploaded = None
    video_deleted = False
    try:
        uploaded = _upload_and_wait(client, path)
        prompt = (
            f"The video is {video_seconds:.1f} seconds long."
            + (f" The operation is: {operation}." if operation else "")
            + " Time every cycle. Reply only with JSON that matches the schema."
        )
        try:
            response = client.models.generate_content(
                model=model,
                contents=[
                    types.Part(
                        file_data=types.FileData(file_uri=uploaded.uri, mime_type=uploaded.mime_type),
                        video_metadata=types.VideoMetadata(fps=fps),
                    ),
                    prompt,
                ],
                config=types.GenerateContentConfig(
                    system_instruction=SYSTEM,
                    response_mime_type="application/json",
                    response_json_schema=SCHEMA,
                    temperature=0,
                ),
            )
        except Exception as exc:  # network, quota, safety block...
            raise TimeStudyError(f"Gemini call failed: {exc}") from exc
    finally:
        if uploaded is not None:
            video_deleted = _delete(client, uploaded.name)
    elapsed_s = time.perf_counter() - started

    try:
        raw = json.loads(response.text or "")
    except json.JSONDecodeError as exc:
        raise TimeStudyError("Gemini did not return valid JSON") from exc
    parsed = parse_timing(raw, video_seconds=video_seconds, fps=fps)
    return VideoTiming(
        **{f.name: getattr(parsed, f.name) for f in fields(parsed)},
        model=model,
        fps=fps,
        video_seconds=video_seconds,
        elapsed_s=elapsed_s,
        video_deleted=video_deleted,
    )


def parse_timing(
    raw: Any,
    *,
    video_seconds: float,
    fps: float | None = None,
    min_confidence: float | None = None,
) -> ParsedTiming:
    """Turn Gemini's JSON into clean, non-overlapping cycles, and decide whether a person should check."""
    if not isinstance(raw, dict) or not isinstance(raw.get("cycles"), list):
        raise TimeStudyError("Gemini's answer has no list of cycles")
    min_confidence = settings.min_confidence if min_confidence is None else min_confidence
    # Gemini only sees one frame every 1/fps seconds, so it cannot place an edge closer than that.
    edge = max(EDGE_TOLERANCE_S, 1 / fps) if fps else EDGE_TOLERANCE_S
    reasons: list[str] = []
    notes = str(raw.get("notes") or "").strip()
    confidence = _number(raw.get("confidence"))
    confidence = 0.0 if confidence is None else min(max(confidence, 0.0), 1.0)
    if confidence < min_confidence:
        reasons.append(f"Gemini's confidence is low ({confidence:.0%})")

    spans: list[tuple[float, float, bool, list[Any]]] = []
    invalid = 0
    latest = 0.0
    for item in raw["cycles"]:
        start = _number(item.get("start_s")) if isinstance(item, dict) else None
        end = _number(item.get("end_s")) if isinstance(item, dict) else None
        if start is None or end is None or end <= start:
            invalid += 1
            continue
        latest = max(latest, end)
        # Rounded once, here, so a sliver of a cycle can't round to zero length later.
        start, end = round(max(start, 0.0), 2), round(min(end, video_seconds), 2)
        if end <= start:
            invalid += 1
            continue
        elements = item.get("work_elements")
        spans.append((start, end, item.get("complete") is not False, elements if isinstance(elements, list) else []))
    spans.sort(key=lambda s: (s[0], s[1]))
    if invalid:
        reasons.append(f"Left out {invalid} cycle(s) with missing or impossible times")
    if latest > video_seconds + edge:
        reasons.append(f"Gemini timed past the end of the video ({latest:.1f}s for a {video_seconds:.1f}s clip)")

    # Only one cycle can be in progress at a time: meet in the middle of small overlaps,
    # and send big ones (one cycle counted twice) to a person.
    for i in range(1, len(spans)):
        prev_start, prev_end, *prev_rest = spans[i - 1]
        start, end, *rest = spans[i]
        overlap = prev_end - start
        if overlap <= 0:
            continue
        if overlap > OVERLAP_TOLERANCE_S:
            reasons.append(f"Two cycles overlap by {overlap:.1f}s near {start:.1f}s")
        boundary = round(max(prev_start, min(end, (start + prev_end) / 2)), 2)
        spans[i - 1] = (prev_start, boundary, *prev_rest)
        spans[i] = (boundary, end, *rest)
    spans = [s for s in spans if s[1] > s[0]]

    # A clip almost always starts and ends part-way through a cycle. Leave those out with a
    # note: whatever Gemini calls them, a cycle touching the edge that is clearly shorter
    # than a normal one was cut off by the clip.
    typical = statistics.median(e - s for s, e, *_ in spans) if spans else 0.0

    def cut_off(span: tuple[float, float, bool, list[Any]]) -> bool:
        return not span[2] or (span[1] - span[0]) < SHORT_EDGE_SHARE * typical

    dropped_edges = 0
    while spans and spans[0][0] <= edge and cut_off(spans[0]):
        spans.pop(0)
        dropped_edges += 1
    while spans and spans[-1][1] >= video_seconds - edge and cut_off(spans[-1]):
        spans.pop()
        dropped_edges += 1
    if dropped_edges:
        notes = _join(notes, f"Left out {dropped_edges} partial cycle(s) at the start or end of the video.")

    cycles = tuple(
        Cycle(
            index=i,
            start_s=round(start, 2),
            end_s=round(end, 2),
            complete=complete,
            elements=_clean_elements(elements, start, end),
        )
        for i, (start, end, complete, elements) in enumerate(spans, start=1)
    )

    if not cycles:
        reasons.append("No complete cycles were found")
    for cycle in cycles:
        if not cycle.complete:
            reasons.append(f"Cycle {cycle.index} looks cut off or interrupted")
    if len(cycles) >= 2:
        median = statistics.median(c.duration_s for c in cycles)
        for before, after in itertools.pairwise(cycles):
            gap = after.start_s - before.end_s
            if gap > MAX_GAP_SHARE * median:
                reasons.append(
                    f"{gap:.1f}s gap between cycles {before.index} and {after.index}: a cycle may be missing"
                )
        if len(cycles) >= 3:
            for cycle in cycles:
                if cycle.duration_s > MERGED_SHARE * median:
                    reasons.append(
                        f"Cycle {cycle.index} is {cycle.duration_s / median:.1f}× a normal cycle: "
                        "two cycles may have been counted as one"
                    )

    return ParsedTiming(
        cycles=cycles,
        confidence=confidence,
        notes=notes,
        check_by_hand=bool(reasons),
        reasons=tuple(reasons),
    )


def video_duration_s(path: Path) -> float:
    """Length of a video in seconds, read locally so we can check Gemini's times against it.

    Seeks to the end and reads the timestamp there, which is right for the variable frame
    rate video phones record. Frame count ÷ nominal fps is only the fallback.
    """
    import cv2

    if not path.is_file():
        raise TimeStudyError(f"Video not found: {path}")
    capture = cv2.VideoCapture(str(path))
    try:
        frames = capture.get(cv2.CAP_PROP_FRAME_COUNT)
        fps = capture.get(cv2.CAP_PROP_FPS)
        nominal = frames / fps if frames > 0 and fps > 0 else 0.0
        seconds = 0.0
        if capture.set(cv2.CAP_PROP_POS_AVI_RATIO, 1) and fps > 0:
            # The timestamp of the last frame, plus that frame's own length.
            seconds = capture.get(cv2.CAP_PROP_POS_MSEC) / 1000 + 1 / fps
    finally:
        capture.release()
    if not 0 < seconds < 2 * nominal + 60:  # seeking unsupported, or a nonsense timestamp
        seconds = nominal
    if seconds <= 0:
        raise TimeStudyError(f"Could not read the video (is it an mp4 or mov?): {path.name}")
    return seconds


def _clean_elements(raw: list[Any], cycle_start: float, cycle_end: float) -> tuple[WorkElement, ...]:
    spans: list[tuple[float, float, str]] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        start, end = _number(item.get("start_s")), _number(item.get("end_s"))
        if start is None or end is None:
            continue
        start, end = round(max(start, cycle_start), 2), round(min(end, cycle_end), 2)
        if end <= start:
            continue
        name = item.get("name")
        spans.append((start, end, name if name in ELEMENTS else "Other"))
    spans.sort()
    elements: list[WorkElement] = []
    for start, end, name in spans:
        if elements and start < elements[-1].end_s:
            start = elements[-1].end_s  # elements happen one after another
        if end > start:
            elements.append(WorkElement(name=name, start_s=start, end_s=end))
    return tuple(elements)


def _upload_and_wait(client: Any, path: Path) -> Any:
    try:
        uploaded = client.files.upload(file=path)
    except Exception as exc:
        raise TimeStudyError(f"Could not upload the video to Gemini: {exc}") from exc
    deadline = time.monotonic() + UPLOAD_TIMEOUT_S
    try:
        while _state(uploaded) == "PROCESSING":
            if time.monotonic() > deadline:
                raise TimeStudyError(f"Gemini was still processing the video after {UPLOAD_TIMEOUT_S:.0f}s")
            time.sleep(UPLOAD_POLL_S)
            try:
                uploaded = client.files.get(name=uploaded.name)
            except Exception as exc:
                raise TimeStudyError(f"Lost track of the uploaded video: {exc}") from exc
        if _state(uploaded) != "ACTIVE":
            raise TimeStudyError(f"Gemini could not process the video (state {_state(uploaded)})")
    except BaseException:
        _delete(client, uploaded.name)
        raise
    return uploaded


def _delete(client: Any, name: str) -> bool:
    try:
        client.files.delete(name=name)
    except Exception:
        # Gemini deletes uploads after 48 hours anyway; say so in the result instead of failing.
        log.warning("Could not delete uploaded video %s", name, exc_info=True)
        return False
    return True


def _state(file: Any) -> str:
    state = getattr(file, "state", None)
    return getattr(state, "name", None) or str(state or "STATE_UNSPECIFIED")


def _default_client() -> Any:
    if not settings.gemini_api_key:
        raise TimeStudyError("GEMINI_API_KEY is not set. Copy .env.example to .env and add your key.")
    from google import genai
    from google.genai import types

    # Videos take a while: fail after 5 minutes rather than hang the request.
    try:
        return genai.Client(api_key=settings.gemini_api_key, http_options=types.HttpOptions(timeout=300_000))
    except Exception as exc:
        raise TimeStudyError(f"Could not set up the Gemini client: {exc}") from exc


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value) if math.isfinite(value) else None


def _join(text: str, sentence: str) -> str:
    return f"{text} {sentence}".strip()
