"""Time a video with Gemini from the command line and print the cycles as JSON.

Run from the repo root:
    python backend/scripts/time_study.py samples/videos/synthetic-label-attach.mp4
    python backend/scripts/time_study.py clip.mp4 --fps 5 --operation "Label attach"

Needs GEMINI_API_KEY in .env. The uploaded video is deleted from Gemini when timing is done.
The last line reports the wall-clock time per clip (upload + processing + Gemini).
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import settings  # noqa: E402
from app.time_study.gemini import TimeStudyError, analyze_video  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("video", type=Path)
    parser.add_argument("--fps", type=float, default=settings.time_study_fps, help="frames per second Gemini samples")
    parser.add_argument("--operation", help='what the operator is doing, e.g. "Label attach"')
    parser.add_argument("--model", default=settings.gemini_model)
    args = parser.parse_args()

    try:
        timing = analyze_video(args.video, operation=args.operation, fps=args.fps, model=args.model)
    except TimeStudyError as exc:
        print(f"Time study failed: {exc}", file=sys.stderr)
        return 1

    print(json.dumps(dataclasses.asdict(timing), indent=2))
    seconds = [c.duration_s for c in timing.cycles]
    mean = f", mean cycle {sum(seconds) / len(seconds):.1f}s" if seconds else ""
    print(
        f"\n{len(timing.cycles)} cycles{mean}, check by hand: {timing.check_by_hand}. "
        f"{timing.model} at {timing.fps:g} fps took {timing.elapsed_s:.1f}s for a {timing.video_seconds:.0f}s clip.",
        file=sys.stderr,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
