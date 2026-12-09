"""Time study accuracy against the stopwatch (#5)."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

from app.time_study import evaluate as ev
from app.time_study.gemini import Cycle, VideoTiming

ROOT = Path(__file__).resolve().parents[2]
TRUTH = [(1.0, 11.0), (11.0, 21.0), (21.0, 33.0), (33.0, 43.0)]


def write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "stopwatch.csv"
    path.write_text(text)
    return path


# --- the stopwatch file ---------------------------------------------------------------------


def test_load_truth_sorts_by_cycle_and_skips_comments(tmp_path) -> None:
    path = write(
        tmp_path,
        "# timed by hand, phone stopwatch\nvideo,cycle,start_s,end_s\n"
        "a.mp4,2,11.0,21.0\na.mp4,1,1.0,11.0\n\nb.mp4,1,0.5,9.5\n",
    )
    assert ev.load_truth(path) == {"a.mp4": [(1.0, 11.0), (11.0, 21.0)], "b.mp4": [(0.5, 9.5)]}


@pytest.mark.parametrize(
    ("text", "error"),
    [
        ("video,cycle,start\n", "missing ['end_s', 'start_s']"),
        ("video,cycle,start_s,end_s\na.mp4,1,x,2\n", "line 2: cycle, start_s and end_s must be numbers"),
        ("video,cycle,start_s,end_s\na.mp4,1,5,5\n", "line 2: end_s must be after start_s"),
        ("video,cycle,start_s,end_s\na.mp4,1,1,2\na.mp4,1,2,3\n", "same cycle number twice"),
    ],
)
def test_bad_stopwatch_files_say_what_is_wrong(tmp_path, text, error) -> None:
    with pytest.raises(ev.TruthFileError, match=error.replace("[", r"\[").replace("]", r"\]")):
        ev.load_truth(write(tmp_path, text))


def test_the_committed_stopwatch_files_load() -> None:
    assert ev.load_truth(ROOT / "samples/videos/stopwatch.csv") == {}  # a template until someone times the clips
    synthetic = ev.load_truth(ROOT / "samples/videos/synthetic-truth.csv")
    assert set(synthetic) == {"synthetic-label-attach.mp4", "synthetic-side-seam.mp4"}


# --- matching -------------------------------------------------------------------------------


def test_iou() -> None:
    assert ev.iou((0, 10), (0, 10)) == 1
    assert ev.iou((0, 10), (5, 15)) == pytest.approx(5 / 15)
    assert ev.iou((0, 10), (10, 20)) == 0


def test_a_perfect_match() -> None:
    m = ev.match_cycles(TRUTH, TRUTH)
    assert len(m.pairs) == 4 and m.missed == () and m.extra == ()


def test_missed_extra_and_merged_cycles() -> None:
    found = [(1.2, 21.0), (21.5, 33.0), (50.0, 60.0)]  # cycles 1+2 merged, cycle 4 missed, one extra
    m = ev.match_cycles(TRUTH, found)
    # The merged cycle overlaps cycle 1 and 2 by 49% and 50%: it is paired with cycle 2 only.
    assert m.pairs == (((11.0, 21.0), (1.2, 21.0)), ((21.0, 33.0), (21.5, 33.0)))
    assert m.missed == ((1.0, 11.0), (33.0, 43.0)) and m.extra == ((50.0, 60.0),)


def test_each_cycle_is_paired_once() -> None:
    m = ev.match_cycles([(0, 10)], [(0, 10), (0.5, 10)])
    assert len(m.pairs) == 1 and m.extra == ((0.5, 10),)


# --- metrics ---------------------------------------------------------------------------------


def test_compare_measures_cycle_and_smv_error() -> None:
    found = [(1.5, 11.0), (11.0, 21.5), (21.0, 33.0), (33.0, 42.0)]  # -0.5, +0.5, 0, -1.0 s
    r = ev.compare("a.mp4", 2, TRUTH, found, elapsed_s=30.0, video_seconds=45.0)
    assert (r.paired, r.missed, r.extra) == (4, 0, 0)
    assert r.duration_mae_s == 0.5  # (0.5 + 0.5 + 0 + 1.0) / 4
    assert r.boundary_mae_s == 0.25  # (0.5 + 0 + 0 + 0.5 + 0 + 0 + 0 + 1.0) / 8
    # Stopwatch mean 10.5 s -> 0.175 min x 1.15 = 0.20125; Gemini mean 10.25 s -> 0.1965
    assert (r.smv_stopwatch, r.smv_linesight) == (0.2, 0.2)
    assert r.smv_diff_pct == 0.0


def test_smv_difference_in_percent() -> None:
    r = ev.compare("a.mp4", 2, [(0, 60), (60, 120)], [(0, 66), (66, 132)])
    assert (r.smv_stopwatch, r.smv_linesight, r.smv_diff_pct) == (1.15, 1.27, 10.4)


def test_nothing_found() -> None:
    r = ev.compare("a.mp4", 2, TRUTH, [])
    assert (r.paired, r.missed, r.duration_mae_s, r.smv_linesight, r.smv_diff_pct) == (0, 4, None, None, None)


def test_summary_weights_by_cycles_and_picks_the_best_fps() -> None:
    rows = [
        ev.compare("a.mp4", 2, TRUTH, [(1.5, 11.0), (11.0, 21.0), (21.0, 33.0)], elapsed_s=20),  # 3 of 4
        ev.compare("a.mp4", 5, TRUTH, [(1.2, 11.0), (11.0, 21.0), (21.0, 33.0), (33.0, 43.2)], elapsed_s=40),
    ]
    two, five = ev.summarize(rows)
    assert (two.fps, two.paired, two.stopwatch_cycles, two.duration_mae_s) == (2, 3, 4, 0.17)
    assert (five.paired, five.duration_mae_s, five.mean_elapsed_s) == (4, 0.1, 40.0)
    assert ev.best_fps([two, five]) is five  # found every cycle


def test_on_a_tie_the_lower_fps_wins() -> None:
    rows = [ev.compare("a.mp4", fps, TRUTH, TRUTH) for fps in (5, 2)]
    assert ev.best_fps(ev.summarize(rows)).fps == 2


def test_report() -> None:
    rows = [ev.compare("synthetic-a.mp4", fps, TRUTH, TRUTH, elapsed_s=30) for fps in (2, 5)]
    text = ev.render_markdown(
        rows, truth_file="samples/videos/x.csv", model="gemini-x", manual_minutes=12, synthetic=True
    )
    assert "> **Synthetic clips.**" in text
    assert "| 2 | 1 | 4 of 4 | 0.00 s | 0.0% | 30 s |" in text
    assert "**2 fps is better** for these clips: it found 4 of 4 cycles with an average error of 0.00 s." in text
    assert "Timing these clips with a stopwatch took about 12 minutes; LineSight took 0.5 minutes at 2 fps." in text
    assert "| synthetic-a.mp4 | 5 | 4 | 4 | 0 | 0 | 0.00 s | 0.00 s | 0.20 | 0.20 | 0.0% | no |" in text
    real = ev.render_markdown(rows[:1], truth_file="t.csv", model="m")
    assert "Synthetic" not in real and "At 2 fps, it found 4 of 4 cycles" in real


# --- the script --------------------------------------------------------------------------------


@pytest.fixture
def script(monkeypatch, tmp_path):
    spec = importlib.util.spec_from_file_location("eval_time_study", ROOT / "backend/scripts/eval_time_study.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "SAVED", tmp_path / "results")
    return module


def fake_analyze(calls):
    truth = ev.load_truth(ROOT / "samples/videos/synthetic-truth.csv")

    def analyze(path, *, fps, model):
        calls.append((path.name, fps))
        shift = 0.2 if fps == 2 else 0.1
        cycles = tuple(
            Cycle(index=i, start_s=s + shift, end_s=e, complete=True, elements=())
            for i, (s, e) in enumerate(truth[path.name], start=1)
        )
        return VideoTiming(
            cycles=cycles,
            confidence=0.9,
            notes="",
            check_by_hand=False,
            reasons=(),
            model="gemini-test",
            fps=fps,
            video_seconds=90.0,
            elapsed_s=15.0 * fps,
            video_deleted=True,
        )

    return analyze


def test_script_times_every_clip_at_every_fps_and_writes_the_report(script, monkeypatch, tmp_path, capsys) -> None:
    calls = []
    monkeypatch.setattr(script, "analyze_video", fake_analyze(calls))
    out = tmp_path / "results.md"
    argv = ["eval", "--truth", str(ROOT / "samples/videos/synthetic-truth.csv"), "--out", str(out)]
    monkeypatch.setattr("sys.argv", argv)
    assert script.main() == 0
    assert sorted(calls) == [
        ("synthetic-label-attach.mp4", 2.0),
        ("synthetic-label-attach.mp4", 5.0),
        ("synthetic-side-seam.mp4", 2.0),
        ("synthetic-side-seam.mp4", 5.0),
    ]
    report = out.read_text()
    assert "Synthetic clips" in report and "`samples/videos/synthetic-truth.csv`" in report
    assert "**5 fps is better**" in report  # its boundaries were closer
    saved = json.loads((tmp_path / "results/synthetic-side-seam@5fps.json").read_text())
    assert saved["model"] == "gemini-test"

    # The report can be rebuilt from the saved answers without Gemini.
    calls.clear()
    monkeypatch.setattr("sys.argv", [*argv, "--from-saved"])
    out.unlink()
    assert script.main() == 0 and calls == [] and out.read_text() == report


def test_script_explains_an_empty_stopwatch_file(script, monkeypatch, capsys) -> None:
    monkeypatch.setattr("sys.argv", ["eval", "--truth", str(ROOT / "samples/videos/stopwatch.csv")])
    assert script.main() == 1
    assert "has no cycles yet: time each clip by hand first" in capsys.readouterr().err


def test_script_needs_saved_results_for_from_saved(script, monkeypatch, capsys) -> None:
    truth = str(ROOT / "samples/videos/synthetic-truth.csv")
    monkeypatch.setattr("sys.argv", ["eval", "--truth", truth, "--from-saved"])
    assert script.main() == 1
    assert "run without --from-saved first" in capsys.readouterr().err
