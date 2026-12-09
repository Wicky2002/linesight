import dataclasses
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.time_study import gemini
from app.time_study.gemini import SCHEMA, TimeStudyError, analyze_video, parse_timing


def cycle(index, start, end, complete=True, elements=()):
    return {
        "index": index,
        "start_s": start,
        "end_s": end,
        "complete": complete,
        "work_elements": [{"name": n, "start_s": s, "end_s": e} for n, s, e in elements],
    }


def answer(*cycles, confidence=0.9, notes="Steady work."):
    return {"cycles": list(cycles), "confidence": confidence, "notes": notes}


def parse(raw, video_seconds=60.0):
    return parse_timing(raw, video_seconds=video_seconds, min_confidence=0.6)


# --- parse_timing: cleaning Gemini's answer ------------------------------------------------


def test_clean_answer_passes_through() -> None:
    timing = parse(
        answer(
            cycle(1, 1.0, 16.0, elements=[("Pick up", 1.0, 4.0), ("Sew", 4.0, 14.5), ("Aside", 14.5, 16.0)]),
            cycle(2, 16.4, 31.0),
            cycle(3, 31.5, 46.6),
        )
    )

    assert [(c.index, c.start_s, c.end_s) for c in timing.cycles] == [(1, 1.0, 16.0), (2, 16.4, 31.0), (3, 31.5, 46.6)]
    assert timing.cycles[0].duration_s == pytest.approx(15.0)
    assert [(e.name, e.duration_s) for e in timing.cycles[0].elements] == [
        ("Pick up", 3.0),
        ("Sew", 10.5),
        ("Aside", 1.5),
    ]
    assert timing.check_by_hand is False
    assert timing.reasons == ()
    assert timing.confidence == 0.9
    assert timing.notes == "Steady work."


def test_cycles_are_sorted_and_renumbered() -> None:
    timing = parse(answer(cycle(7, 20.0, 30.0), cycle(2, 0.5, 10.0), cycle(2, 10.0, 20.0)))
    assert [(c.index, c.start_s) for c in timing.cycles] == [(1, 0.5), (2, 10.0), (3, 20.0)]


def test_small_overlap_meets_in_the_middle() -> None:
    timing = parse(answer(cycle(1, 1.0, 11.3), cycle(2, 11.0, 21.0)))
    assert [(c.start_s, c.end_s) for c in timing.cycles] == [(1.0, 11.15), (11.15, 21.0)]
    assert timing.check_by_hand is False


def test_big_overlap_is_fixed_and_sent_to_a_person() -> None:
    timing = parse(answer(cycle(1, 1.0, 14.0), cycle(2, 10.0, 21.0)))

    first, second = timing.cycles
    assert first.end_s == second.start_s == 12.0
    assert timing.check_by_hand is True
    assert timing.reasons == ("Two cycles overlap by 4.0s near 10.0s",)


def test_times_past_the_clip_are_clamped_and_sent_to_a_person() -> None:
    timing = parse(answer(cycle(1, 1.0, 11.0), cycle(2, 11.0, 21.0), cycle(3, 21.0, 31.0), cycle(4, 51.0, 75.0)))
    assert timing.cycles[-1].end_s == 60.0
    assert "Gemini timed past the end of the video (75.0s for a 60.0s clip)" in timing.reasons


def test_a_sliver_that_rounds_to_nothing_is_dropped() -> None:
    timing = parse(answer(cycle(1, 1.0, 11.0), cycle(2, 11.001, 11.004), cycle(3, 11.0, 21.0)))
    assert all(c.duration_s > 0 for c in timing.cycles)
    assert len(timing.cycles) == 2


def test_cycles_with_impossible_times_are_dropped_and_reported() -> None:
    timing = parse(answer(cycle(1, 1.0, 11.0), cycle(2, 9.5, 9.5), cycle(3, 11.0, 21.0), cycle(4, 70.0, 80.0)))
    assert [(c.start_s, c.end_s) for c in timing.cycles] == [(1.0, 11.0), (11.0, 21.0)]
    assert "Left out 2 cycle(s) with missing or impossible times" in timing.reasons


def test_partial_cycles_at_the_clip_edges_are_left_out_quietly() -> None:
    timing = parse(
        answer(
            cycle(1, 0.0, 6.0, complete=False),
            cycle(2, 6.3, 21.0),
            cycle(3, 21.4, 36.0),
            cycle(4, 36.3, 50.0),
            cycle(5, 50.2, 60.0, complete=False),
        )
    )

    assert [(c.index, c.start_s) for c in timing.cycles] == [(1, 6.3), (2, 21.4), (3, 36.3)]
    assert timing.check_by_hand is False
    assert timing.notes == "Steady work. Left out 2 partial cycle(s) at the start or end of the video."


def test_short_edge_cycles_are_partial_even_if_gemini_says_complete() -> None:
    timing = parse(answer(cycle(1, 0.0, 6.2), cycle(2, 6.2, 21.0), cycle(3, 21.0, 36.0), cycle(4, 36.0, 51.0)))
    assert [c.start_s for c in timing.cycles] == [6.2, 21.0, 36.0]
    assert timing.check_by_hand is False


def test_full_length_cycle_at_the_edge_is_kept() -> None:
    timing = parse(answer(cycle(1, 0.0, 15.0), cycle(2, 15.0, 30.0), cycle(3, 30.0, 45.0), cycle(4, 45.0, 60.0)))
    assert len(timing.cycles) == 4


def test_edge_tolerance_follows_the_sampling_rate() -> None:
    # At 1 fps the last frame Gemini sees can be almost a second before the clip ends.
    raw = answer(cycle(1, 1.0, 16.0), cycle(2, 16.0, 31.0), cycle(3, 31.0, 46.0), cycle(4, 46.0, 59.2, complete=False))
    at_1_fps = parse_timing(raw, video_seconds=60.0, fps=1, min_confidence=0.6)
    at_5_fps = parse_timing(raw, video_seconds=60.0, fps=5, min_confidence=0.6)
    assert (len(at_1_fps.cycles), at_1_fps.check_by_hand) == (3, False)
    assert (len(at_5_fps.cycles), at_5_fps.check_by_hand) == (4, True)


def test_double_length_cycle_may_be_two_merged() -> None:
    timing = parse(answer(cycle(1, 1.0, 16.0), cycle(2, 16.0, 46.6), cycle(3, 46.6, 61.0), cycle(4, 61.0, 76.0)), 90)
    assert timing.reasons == ("Cycle 2 is 2.0× a normal cycle: two cycles may have been counted as one",)


def test_interrupted_cycle_in_the_middle_needs_a_person() -> None:
    timing = parse(answer(cycle(1, 1.0, 15.0), cycle(2, 15.3, 28.0, complete=False), cycle(3, 28.2, 42.0)))
    assert len(timing.cycles) == 3
    assert timing.cycles[1].complete is False
    assert timing.reasons == ("Cycle 2 looks cut off or interrupted",)


def test_long_gap_may_hide_a_missed_cycle() -> None:
    timing = parse(answer(cycle(1, 1.0, 11.0), cycle(2, 11.2, 21.0), cycle(3, 31.0, 41.0)))
    assert timing.check_by_hand is True
    assert timing.reasons == ("10.0s gap between cycles 2 and 3: a cycle may be missing",)


@pytest.mark.parametrize(("confidence", "expected"), [(0.4, 0.4), (None, 0.0), ("high", 0.0), (7, 1.0)])
def test_low_or_missing_confidence_needs_a_person(confidence, expected) -> None:
    timing = parse(answer(cycle(1, 1.0, 11.0), cycle(2, 11.2, 21.0), confidence=confidence))
    assert timing.confidence == expected
    assert timing.check_by_hand is (expected < 0.6)


def test_no_cycles_needs_a_person() -> None:
    timing = parse(answer())
    assert timing.cycles == ()
    assert timing.reasons == ("No complete cycles were found",)


def test_elements_are_clipped_to_their_cycle_and_never_overlap() -> None:
    timing = parse(
        answer(
            cycle(
                1,
                10.0,
                20.0,
                elements=[
                    ("Sew", 13.0, 18.0),
                    ("Pick up", 9.0, 11.0),
                    ("Align", 10.8, 13.5),
                    ("Dance", 18.0, 19.0),
                    ("Aside", 19.0, 25.0),
                    ("Sew", 15.0, 16.0),
                ],
            )
        )
    )
    assert [(e.name, e.start_s, e.end_s) for e in timing.cycles[0].elements] == [
        ("Pick up", 10.0, 11.0),
        ("Align", 11.0, 13.5),
        ("Sew", 13.5, 18.0),
        ("Other", 18.0, 19.0),
        ("Aside", 19.0, 20.0),
    ]


def test_malformed_items_are_skipped() -> None:
    timing = parse(answer("junk", {"start_s": "1", "end_s": 5}, {"start_s": True, "end_s": 5}, cycle(1, 1.0, 11.0)))
    assert len(timing.cycles) == 1


@pytest.mark.parametrize("raw", [None, [], {"cycles": "none"}, {"notes": "no cycles key"}])
def test_answer_without_a_cycle_list_is_an_error(raw) -> None:
    with pytest.raises(TimeStudyError, match="no list of cycles"):
        parse(raw)


def test_schema_asks_for_everything_the_issue_lists() -> None:
    item = SCHEMA["properties"]["cycles"]["items"]
    assert {"index", "start_s", "end_s", "work_elements"} <= set(item["required"])
    assert {"cycles", "confidence", "notes"} <= set(SCHEMA["required"])
    assert item["properties"]["work_elements"]["items"]["properties"]["name"]["enum"][:4] == [
        "Pick up",
        "Align",
        "Sew",
        "Aside",
    ]


# --- analyze_video: Files API, settings and clean-up (Gemini faked) -----------------------


@pytest.fixture
def video(tmp_path: Path) -> Path:
    import cv2
    import numpy as np

    path = tmp_path / "clip.mp4"
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 10, (64, 48))
    for _ in range(300):  # 30 s
        writer.write(np.zeros((48, 64, 3), dtype=np.uint8))
    writer.release()
    return path


class FakeClient:
    def __init__(self, reply: str | Exception = "", states=("PROCESSING", "ACTIVE")) -> None:
        self.reply = reply
        self.states = list(states)
        self.deleted: list[str] = []
        self.calls: list[dict] = []
        self.files = SimpleNamespace(upload=self._upload, get=self._get, delete=self._delete)
        self.models = SimpleNamespace(generate_content=self._generate)

    def _file(self):
        return SimpleNamespace(
            name="files/abc",
            uri="https://g/files/abc",
            mime_type="video/mp4",
            state=SimpleNamespace(name=self.states.pop(0)),
        )

    def _upload(self, file):
        return self._file()

    def _get(self, name):
        return self._file()

    def _delete(self, name):
        self.deleted.append(name)

    def _generate(self, **kwargs):
        self.calls.append(kwargs)
        if isinstance(self.reply, Exception):
            raise self.reply
        return SimpleNamespace(text=self.reply)


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    monkeypatch.setattr(gemini.time, "sleep", lambda s: None)


def test_analyze_video_end_to_end(video: Path) -> None:
    client = FakeClient(json.dumps(answer(cycle(1, 0.5, 10.0), cycle(2, 10.2, 20.0), cycle(3, 20.1, 29.5))))

    timing = analyze_video(video, operation="Label attach", fps=5, model="gemini-test", client=client)

    assert len(timing.cycles) == 3
    assert timing.video_seconds == pytest.approx(30.0)
    assert (timing.fps, timing.model, timing.video_deleted) == (5, "gemini-test", True)
    assert timing.elapsed_s >= 0
    assert client.deleted == ["files/abc"]
    call = client.calls[0]
    assert call["model"] == "gemini-test"
    assert call["config"].temperature == 0
    assert call["config"].response_json_schema is SCHEMA
    video_part, prompt = call["contents"]
    assert video_part.video_metadata.fps == 5
    assert "30.0 seconds long" in prompt and "Label attach" in prompt


def test_fps_defaults_to_the_setting(video: Path, monkeypatch) -> None:
    monkeypatch.setattr(gemini, "settings", dataclasses.replace(gemini.settings, time_study_fps=1.0))
    client = FakeClient(json.dumps(answer()), states=("ACTIVE",))
    assert analyze_video(video, client=client).fps == 1.0


@pytest.mark.parametrize("fps", [0, -1, 11])
def test_fps_out_of_range_is_rejected(video: Path, fps: float) -> None:
    with pytest.raises(TimeStudyError, match="fps must be between"):
        analyze_video(video, fps=fps, client=FakeClient())


def test_video_is_deleted_even_when_gemini_fails(video: Path) -> None:
    client = FakeClient(RuntimeError("quota"))
    with pytest.raises(TimeStudyError, match="Gemini call failed: quota"):
        analyze_video(video, client=client)
    assert client.deleted == ["files/abc"]


def test_video_is_deleted_when_processing_fails(video: Path) -> None:
    client = FakeClient(states=("PROCESSING", "FAILED"))
    with pytest.raises(TimeStudyError, match="could not process the video"):
        analyze_video(video, client=client)
    assert client.deleted == ["files/abc"]
    assert client.calls == []


def test_processing_timeout_gives_up_and_deletes(video: Path, monkeypatch) -> None:
    monkeypatch.setattr(gemini, "UPLOAD_TIMEOUT_S", -1)
    client = FakeClient(states=("PROCESSING",) * 3)
    with pytest.raises(TimeStudyError, match="still processing"):
        analyze_video(video, client=client)
    assert client.deleted == ["files/abc"]


def test_network_error_while_processing_is_a_time_study_error(video: Path) -> None:
    client = FakeClient()

    def broken(name):
        raise ConnectionError("reset")

    client.files.get = broken
    with pytest.raises(TimeStudyError, match="Lost track of the uploaded video: reset"):
        analyze_video(video, client=client)
    assert client.deleted == ["files/abc"]


def test_failed_delete_is_reported_not_raised(video: Path) -> None:
    client = FakeClient(json.dumps(answer()), states=("ACTIVE",))

    def refuse(name):
        raise RuntimeError("network")

    client.files.delete = refuse
    assert analyze_video(video, client=client).video_deleted is False


def test_invalid_json_is_an_error(video: Path) -> None:
    client = FakeClient("not json", states=("ACTIVE",))
    with pytest.raises(TimeStudyError, match="valid JSON"):
        analyze_video(video, client=client)
    assert client.deleted == ["files/abc"]


def test_missing_or_unreadable_video(tmp_path: Path) -> None:
    with pytest.raises(TimeStudyError, match="not found"):
        analyze_video(tmp_path / "nope.mp4", client=FakeClient())
    junk = tmp_path / "junk.mp4"
    junk.write_bytes(b"version https://git-lfs.github.com/spec/v1\n")  # an LFS pointer, not a video
    with pytest.raises(TimeStudyError, match="Could not read the video"):
        analyze_video(junk, client=FakeClient())


def test_missing_api_key_is_a_clear_error(video: Path, monkeypatch) -> None:
    monkeypatch.setattr(gemini, "settings", dataclasses.replace(gemini.settings, gemini_api_key=None))
    with pytest.raises(TimeStudyError, match="GEMINI_API_KEY is not set"):
        analyze_video(video)


# --- settings -------------------------------------------------------------------------------


@pytest.mark.parametrize(("raw", "expected"), [("", 0.6), ("  ", 0.6), ("0.75", 0.75)])
def test_number_settings_fall_back_to_the_default_when_blank(monkeypatch, raw, expected) -> None:
    from app.config import _float

    monkeypatch.setenv("MIN_CONFIDENCE", raw)
    assert _float("MIN_CONFIDENCE", 0.6, 0, 1) == expected


@pytest.mark.parametrize(
    ("raw", "message"), [("two", "must be a number"), ("1.5", "must be between 0 and 1"), ("nan", "")]
)
def test_bad_number_settings_say_what_is_wrong(monkeypatch, raw, message) -> None:
    from app.config import _float

    monkeypatch.setenv("MIN_CONFIDENCE", raw)
    with pytest.raises(ValueError, match=f"MIN_CONFIDENCE {message}"):
        _float("MIN_CONFIDENCE", 0.6, 0, 1)
