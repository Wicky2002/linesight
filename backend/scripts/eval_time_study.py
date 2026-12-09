"""Compare the Gemini time study with stopwatch times and write docs/results/time-study.md (issue #5).

Run from the repo root (needs GEMINI_API_KEY in .env):
    python backend/scripts/eval_time_study.py                       # samples/videos/stopwatch.csv
    python backend/scripts/eval_time_study.py --fps 2 5 --manual-minutes 25
    python backend/scripts/eval_time_study.py --truth samples/videos/synthetic-truth.csv   # dry run

Every clip named in the truth file is timed once per fps and model. Gemini's answers are
saved in samples/videos/results/ and reused on the next run (--retime times them again), so
a run that stops half-way does not pay twice. To be sure Gemini is not called at all:
    python backend/scripts/eval_time_study.py --from-saved
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from app.config import settings  # noqa: E402
from app.time_study.evaluate import Comparison, TruthFileError, compare, load_truth, render_markdown  # noqa: E402
from app.time_study.gemini import TimeStudyError, analyze_video  # noqa: E402

VIDEOS = ROOT / "samples" / "videos"
SAVED = VIDEOS / "results"


def shown(path: Path) -> str:
    path = path.resolve()
    return path.relative_to(ROOT).as_posix() if path.is_relative_to(ROOT) else str(path)


def saved_path(video: str, fps: float, model: str) -> Path:
    return SAVED / f"{video}@{fps:g}fps@{model}.json"


class SavedResultError(Exception):
    pass


def load_saved(path: Path) -> dict:
    try:
        timing = json.loads(path.read_text())
    except json.JSONDecodeError:
        timing = None
    if not isinstance(timing, dict) or not isinstance(timing.get("cycles"), list):
        raise SavedResultError(f"{shown(path)} is damaged: delete it and run again")
    return timing


def time_clip(video: str, fps: float, model: str, *, from_saved: bool, retime: bool) -> dict:
    path = saved_path(video, fps, model)
    if path.exists() and not retime:
        return load_saved(path)
    if from_saved:
        raise FileNotFoundError(f"no saved result {shown(path)}; run without --from-saved first")
    print(f"timing {video} at {fps:g} fps...", file=sys.stderr)
    timing = dataclasses.asdict(analyze_video(VIDEOS / video, fps=fps, model=model))
    SAVED.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(timing, indent=2) + "\n")
    return timing


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--truth", type=Path, default=VIDEOS / "stopwatch.csv", help="video,cycle,start_s,end_s")
    parser.add_argument("--fps", type=float, nargs="+", default=[2.0, 5.0], help="sampling rates to try")
    parser.add_argument("--model", default=settings.gemini_model)
    parser.add_argument("--manual-minutes", type=float, help="how long timing the clips by hand took")
    parser.add_argument("--from-saved", action="store_true", help="only use saved results, never call Gemini")
    parser.add_argument("--retime", action="store_true", help="time every clip again, even if saved")
    parser.add_argument("--out", type=Path, default=ROOT / "docs" / "results" / "time-study.md")
    args = parser.parse_args()

    try:
        truth = load_truth(args.truth)
    except (OSError, TruthFileError) as exc:
        print(f"Cannot read the stopwatch times: {exc}", file=sys.stderr)
        return 1
    if not truth:
        print(f"{args.truth} has no cycles yet: time each clip by hand first (see samples/README.md).", file=sys.stderr)
        return 1

    results: list[Comparison] = []
    for video, spans in sorted(truth.items()):
        if not (VIDEOS / video).exists() and not args.from_saved:
            print(f"Missing clip samples/videos/{video}", file=sys.stderr)
            return 1
        for fps in args.fps:
            try:
                timing = time_clip(video, fps, args.model, from_saved=args.from_saved, retime=args.retime)
            except (TimeStudyError, FileNotFoundError, SavedResultError) as exc:
                print(f"{video} at {fps:g} fps: {exc}", file=sys.stderr)
                return 1
            # Every cycle the product keeps, as the time-study endpoint uses them for its SMV
            # (the half cycles at the clip's edges are already dropped by parse_timing).
            found = [(c["start_s"], c["end_s"]) for c in timing["cycles"]]
            results.append(
                compare(
                    video,
                    fps,
                    spans,
                    found,
                    elapsed_s=timing.get("elapsed_s"),
                    video_seconds=timing.get("video_seconds"),
                    check_by_hand=bool(timing.get("check_by_hand")),
                )
            )

    report = render_markdown(
        results,
        truth_file=args.truth.resolve().relative_to(ROOT).as_posix()
        if args.truth.resolve().is_relative_to(ROOT)
        else str(args.truth),
        model=args.model,
        manual_minutes=args.manual_minutes,
        synthetic=all(v.startswith("synthetic-") for v in truth),
    )
    args.out.write_text(report)
    print(report)
    print(f"wrote {args.out}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
