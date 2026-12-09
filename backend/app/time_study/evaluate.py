"""How close is the Gemini time study to a stopwatch? (issue #5)

Compares the cycles Gemini found in a clip with cycles timed by hand:

- Each found cycle is paired with the hand-timed cycle it overlaps most (one to one, by
  intersection over union, at least MIN_IOU). Unpaired ones are "missed" or "extra".
- Cycle error: mean absolute difference in cycle length (s) over the paired cycles, and
  mean absolute difference of their start and end times (s).
- SMV difference: the SMV from Gemini's cycles against the SMV from the stopwatch cycles,
  same rating and allowance, in percent.

The numbers go into docs/results/time-study.md through backend/scripts/eval_time_study.py.
"""

from __future__ import annotations

import csv
import math
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from statistics import fmean

from app.time_study.smv import NoAcceptedCyclesError, compute_smv

MIN_IOU = 0.5
Span = tuple[float, float]


class TruthFileError(ValueError):
    pass


def load_truth(path: Path) -> dict[str, list[Span]]:
    """`video,cycle,start_s,end_s` rows -> {video file name: [(start, end), ...] in cycle order}."""
    # utf-8-sig: spreadsheet apps save CSV with a byte-order mark.
    with path.open(newline="", encoding="utf-8-sig") as f:
        numbered = [(n, row) for n, row in enumerate(f, start=1) if row.strip() and not row.lstrip().startswith("#")]
    reader = csv.DictReader(row for _, row in numbered)
    missing = {"video", "cycle", "start_s", "end_s"} - set(reader.fieldnames or [])
    if missing:
        raise TruthFileError(f"{path.name} needs the columns video, cycle, start_s, end_s (missing {sorted(missing)})")

    by_video: dict[str, list[tuple[int, Span]]] = defaultdict(list)
    for (line, _), row in zip(numbered[1:], reader, strict=False):  # line = the line number in the file
        try:
            cycle, start, end = int(row["cycle"]), float(row["start_s"]), float(row["end_s"])
        except (TypeError, ValueError):
            raise TruthFileError(f"{path.name} line {line}: cycle, start_s and end_s must be numbers") from None
        if not (math.isfinite(start) and math.isfinite(end)):
            raise TruthFileError(f"{path.name} line {line}: start_s and end_s must be seconds, not {row['start_s']}")
        if end <= start or start < 0:
            raise TruthFileError(f"{path.name} line {line}: end_s must be after start_s (and start_s >= 0)")
        by_video[row["video"].strip()].append((cycle, (start, end)))

    truth = {}
    for video, rows in by_video.items():
        cycles = [c for c, _ in rows]
        if len(set(cycles)) != len(cycles):
            raise TruthFileError(f"{path.name}: {video} has the same cycle number twice")
        truth[video] = [span for _, span in sorted(rows)]
    return truth


def iou(a: Span, b: Span) -> float:
    inter = max(0.0, min(a[1], b[1]) - max(a[0], b[0]))
    union = max(a[1], b[1]) - min(a[0], b[0])
    return inter / union if union > 0 else 0.0


@dataclass(frozen=True)
class Match:
    pairs: tuple[tuple[Span, Span], ...]  # (stopwatch, gemini)
    missed: tuple[Span, ...]  # stopwatch cycles Gemini did not find
    extra: tuple[Span, ...]  # Gemini cycles with no stopwatch cycle


def match_cycles(truth: Sequence[Span], found: Sequence[Span], min_iou: float = MIN_IOU) -> Match:
    candidates = sorted(
        ((iou(t, f), i, j) for i, t in enumerate(truth) for j, f in enumerate(found) if iou(t, f) >= min_iou),
        reverse=True,
    )
    used_t, used_f, pairs = set(), set(), []
    for _, i, j in candidates:  # best overlaps first, each cycle used once
        if i not in used_t and j not in used_f:
            used_t.add(i), used_f.add(j)
            pairs.append((truth[i], found[j]))
    pairs.sort()
    return Match(
        pairs=tuple(pairs),
        missed=tuple(t for i, t in enumerate(truth) if i not in used_t),
        extra=tuple(f for j, f in enumerate(found) if j not in used_f),
    )


def _smv(spans: Iterable[Span]) -> tuple[float, float] | None:
    """(SMV as shown, rounded; SMV unrounded, for comparing) or None."""
    durations = {i: round(e - s, 2) for i, (s, e) in enumerate(spans, start=1)}
    if not durations:
        return None
    try:
        result = compute_smv(durations)
    except (NoAcceptedCyclesError, ValueError):
        return None
    return result.smv, result.basic_min * (1 + result.allowance)


@dataclass(frozen=True)
class Comparison:
    video: str
    fps: float
    stopwatch_cycles: int
    found_cycles: int
    paired: int
    missed: int
    extra: int
    duration_mae_s: float | None  # mean |Gemini cycle length - stopwatch cycle length|, unrounded
    boundary_mae_s: float | None  # mean |start/end difference|, unrounded
    smv_stopwatch: float | None  # as shown (2 decimals)
    smv_linesight: float | None
    smv_diff_pct: float | None  # (LineSight - stopwatch) / stopwatch, from the unrounded SMVs
    elapsed_s: float | None  # LineSight wall clock: upload + processing + Gemini
    video_seconds: float | None
    check_by_hand: bool


def compare(
    video: str,
    fps: float,
    truth: Sequence[Span],
    found: Sequence[Span],
    *,
    elapsed_s: float | None = None,
    video_seconds: float | None = None,
    check_by_hand: bool = False,
) -> Comparison:
    m = match_cycles(truth, found)
    durations = [abs((f[1] - f[0]) - (t[1] - t[0])) for t, f in m.pairs]
    boundaries = [abs(f[k] - t[k]) for t, f in m.pairs for k in (0, 1)]
    smv_t, smv_f = _smv(truth), _smv(found)
    diff = 100 * (smv_f[1] - smv_t[1]) / smv_t[1] if smv_t and smv_f else None
    return Comparison(
        video=video,
        fps=fps,
        stopwatch_cycles=len(truth),
        found_cycles=len(found),
        paired=len(m.pairs),
        missed=len(m.missed),
        extra=len(m.extra),
        duration_mae_s=fmean(durations) if durations else None,
        boundary_mae_s=round(fmean(boundaries), 2) if boundaries else None,
        smv_stopwatch=smv_t[0] if smv_t else None,
        smv_linesight=smv_f[0] if smv_f else None,
        smv_diff_pct=diff,
        elapsed_s=elapsed_s,
        video_seconds=video_seconds,
        check_by_hand=check_by_hand,
    )


@dataclass(frozen=True)
class FpsSummary:
    fps: float
    clips: int
    paired: int
    stopwatch_cycles: int
    extra: int  # cycles Gemini found that the stopwatch did not
    duration_mae_s: float | None  # over every paired cycle of every clip
    mean_abs_smv_diff_pct: float | None
    mean_elapsed_s: float | None


def summarize(results: Sequence[Comparison]) -> list[FpsSummary]:
    out = []
    for fps in sorted({r.fps for r in results}):
        rows = [r for r in results if r.fps == fps]
        weighted = [(r.duration_mae_s, r.paired) for r in rows if r.duration_mae_s is not None]
        paired = sum(n for _, n in weighted)
        smv = [abs(r.smv_diff_pct) for r in rows if r.smv_diff_pct is not None]
        elapsed = [r.elapsed_s for r in rows if r.elapsed_s is not None]
        out.append(
            FpsSummary(
                fps=fps,
                clips=len(rows),
                paired=sum(r.paired for r in rows),
                stopwatch_cycles=sum(r.stopwatch_cycles for r in rows),
                extra=sum(r.extra for r in rows),
                duration_mae_s=sum(e * n for e, n in weighted) / paired if paired else None,
                mean_abs_smv_diff_pct=fmean(smv) if smv else None,
                mean_elapsed_s=fmean(elapsed) if elapsed else None,
            )
        )
    return out


def agreement(s: FpsSummary) -> float:
    """Share of cycles both agree on: paired / (stopwatch cycles + extra ones). Split cycles cost."""
    total = s.stopwatch_cycles + s.extra
    return s.paired / total if total else 0.0


def best_fps(summaries: Sequence[FpsSummary]) -> FpsSummary | None:
    """Most cycles agreed on (missed and extra both count), then the smallest cycle error,
    then the smallest SMV difference, then the lower fps."""
    scored = [s for s in summaries if s.duration_mae_s is not None]
    if not scored:
        return None
    return min(
        scored,
        key=lambda s: (
            -round(agreement(s), 6),
            s.duration_mae_s,
            s.mean_abs_smv_diff_pct if s.mean_abs_smv_diff_pct is not None else float("inf"),
            s.fps,  # same accuracy: fewer frames is cheaper
        ),
    )


def _n(value: float | None, unit: str = "", digits: int = 2) -> str:
    return "–" if value is None else f"{value:.{digits}f}{unit}"


def render_markdown(
    results: Sequence[Comparison],
    *,
    truth_file: str,
    model: str,
    manual_minutes: float | None = None,
    synthetic: bool = False,
) -> str:
    summaries = summarize(results)
    best = best_fps(summaries)
    lines = ["# Time study accuracy (#5)", ""]
    if synthetic:
        lines += [
            "> **Synthetic clips.** These numbers compare Gemini with the exact cycle times the clips",
            "> were generated with, not with a real operator. Replace them with real clips and",
            "> stopwatch times before quoting them.",
            "",
        ]
    lines += [
        f"Gemini model `{model}` against hand-timed cycles in `{truth_file}`. Generated by",
        "`python backend/scripts/eval_time_study.py`; a cycle counts as found when it overlaps the",
        f"stopwatch cycle by at least {MIN_IOU:.0%} (intersection over union).",
        "",
        "## Summary",
        "",
        "| fps | clips | cycles found | extra cycles | avg cycle error | avg SMV difference "
        "| LineSight time per clip |",
        "|---|---|---|---|---|---|---|",
    ]
    for s in summaries:
        lines.append(
            f"| {s.fps:g} | {s.clips} | {s.paired} of {s.stopwatch_cycles} | {s.extra} | "
            f"{_n(s.duration_mae_s, ' s')} | "
            f"{_n(s.mean_abs_smv_diff_pct, '%', 1)} | {_n(s.mean_elapsed_s, ' s', 0)} |"
        )
    lines.append("")
    if best:
        others = [s for s in summaries if s is not best]
        why = (
            f"it found {best.paired} of {best.stopwatch_cycles} cycles"
            + (f" (and {best.extra} extra)" if best.extra else "")
            + f" with an average error of {best.duration_mae_s:.2f} s"
        )
        lines.append(
            f"**{best.fps:g} fps is better** for these clips: {why}." if others else f"At {best.fps:g} fps, {why}."
        )
        lines.append("")
    if manual_minutes is not None and best and best.mean_elapsed_s is not None:
        total = sum(r.elapsed_s or 0 for r in results if r.fps == best.fps)
        lines += [
            f"Timing these clips with a stopwatch took about {manual_minutes:g} minutes; LineSight took "
            f"{total / 60:.1f} minutes at {best.fps:g} fps.",
            "",
        ]
    lines += [
        "## Per clip",
        "",
        "| clip | fps | stopwatch cycles | found | missed | extra | cycle error | start/end error "
        "| SMV stopwatch | SMV LineSight | SMV difference | check by hand |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in sorted(results, key=lambda r: (r.video, r.fps)):
        lines.append(
            f"| {r.video} | {r.fps:g} | {r.stopwatch_cycles} | {r.paired} | {r.missed} | {r.extra} | "
            f"{_n(r.duration_mae_s, ' s')} | {_n(r.boundary_mae_s, ' s')} | {_n(r.smv_stopwatch)} | "
            f"{_n(r.smv_linesight)} | {_n(r.smv_diff_pct, '%', 1)} | {'yes' if r.check_by_hand else 'no'} |"
        )
    lines += [
        "",
        "Cycle error is the mean absolute difference in cycle length between Gemini and the stopwatch;",
        "start/end error is the same for the cycle boundaries. SMV uses rating 100% and 15% allowance",
        "for both, so the difference comes only from the timing.",
        "",
    ]
    return "\n".join(lines)
