import dataclasses
import json
from pathlib import Path

import pytest

from app.line_planning import explain as explain_module
from app.line_planning.balance import LinePlanError, Operation, balance, simple_layout
from app.line_planning.explain import explain, facts, template

SAMPLE = Path(__file__).resolve().parents[2] / "samples" / "line-planning" / "ST-1043-polo.json"


def ops(*smvs: float) -> list[Operation]:
    return [Operation(id=f"op-{i}", name=f"Job {i}", smv=smv, sequence=i) for i, smv in enumerate(smvs, start=1)]


def sample():
    spec = json.loads(SAMPLE.read_text())
    operations = [Operation(o["id"], o["name"], o["smv"], o["sequence"], o["machine"]) for o in spec["operations"]]
    return spec, operations


def stations(plan) -> list[tuple[tuple[str, ...], int]]:
    return [(s.operation_ids, s.workers) for s in plan.assignments]


# --- solver ---------------------------------------------------------------------------------


def test_known_answer_splits_work_evenly() -> None:
    result = balance(ops(3, 3, 2, 2, 2), workers=2)

    assert result.after.cycle_time_min == 6.0
    assert result.after.efficiency == 1.0
    assert result.after.pieces_per_hour == 10.0
    assert sorted(sorted(s.operation_ids) for s in result.after.assignments) == [
        ["op-1", "op-2"],
        ["op-3", "op-4", "op-5"],
    ]
    assert result.optimal is True


def test_precedence_keeps_the_line_in_order() -> None:
    chain = [("op-1", "op-2"), ("op-2", "op-3"), ("op-3", "op-4")]
    free = balance(ops(1, 1, 3, 3), workers=2)
    ordered = balance(ops(1, 1, 3, 3), workers=2, precedence=chain)

    assert free.after.cycle_time_min == 4.0  # {1, 3} and {1, 3}
    assert ordered.after.cycle_time_min == 5.0  # {1, 1, 3} then {3}
    assert stations(ordered.after) == [(("op-1", "op-2", "op-3"), 1), (("op-4",), 1)]


def test_people_share_a_heavy_operation_but_never_a_mixed_group() -> None:
    result = balance(ops(2.0, 0.5, 0.5), workers=4)

    assert result.after.cycle_time_min == 1.0
    assert sum(s.workers for s in result.after.assignments) == 4
    for s in result.after.assignments:
        if s.workers > 1:
            assert len(s.operation_ids) == 1


def test_people_can_share_jobs_on_the_same_machine_type() -> None:
    work = [
        Operation("op-1", "Sleeve hem", 0.5, 1, "flatlock"),
        Operation("op-2", "Bottom hem", 0.5, 2, "Flatlock "),
        Operation("op-3", "Cuff hem", 0.5, 3, "flatlock"),
        Operation("op-4", "Side seam", 0.5, 4, "overlock"),
    ]
    result = balance(work, workers=3)
    # Two people share the three flatlock jobs (0.75 min each). All four shared by three people
    # would be 0.667, but nobody can run the flatlock and the overlock at once.
    assert stations(result.after) == [(("op-1", "op-2", "op-3"), 2), (("op-4",), 1)]
    assert result.after.cycle_time_min == 0.75
    # Two flatlock jobs on one station with two people is a valid current layout.
    seed_like = balance(work, workers=3, current=[["op-1", "op-2", "op-3"], ["op-4"]], current_workers=[2, 1])
    assert seed_like.moved_operation_ids == ()


def test_every_operation_is_placed_once_and_every_person_used() -> None:
    spec, operations = sample()
    for workers in (1, 3, 6, 9, 14):
        result = balance(operations, workers=workers)
        placed = [o for s in result.after.assignments for o in s.operation_ids]
        assert sorted(placed) == sorted(op.id for op in operations)
        assert sum(s.workers for s in result.after.assignments) == workers
        assert result.after.cycle_time_min <= result.before.cycle_time_min


def test_sample_style_ten_operations_six_workers() -> None:
    spec, operations = sample()
    result = balance(
        operations,
        spec["workers"],
        target_per_hour=spec["target_per_hour"],
        precedence=[tuple(p) for p in spec["precedence"]],
        current=spec["current"]["stations"],
        current_workers=spec["current"]["workers"],
    )

    assert len(operations) == 10 and result.workers == 6
    assert result.before_source == "given"
    # Before: sleeve attach + side seam on one person holds the line at 1.65 min.
    assert (result.before.bottleneck_operation_id, result.before.cycle_time_min) == ("op-05", 1.65)
    assert (result.before.pieces_per_hour, result.before.efficiency) == (36.4, 0.646)
    # After: two single-needle operators share collar attach, placket set and label attach.
    assert result.moved_operation_ids == ("op-03", "op-06", "op-09")
    assert ((("op-03", "op-04", "op-09"), 2)) in stations(result.after)
    assert (result.after.bottleneck_operation_id, result.after.cycle_time_min) == ("op-04", 1.125)
    assert (result.after.pieces_per_hour, result.after.efficiency) == (53.3, 0.948)
    assert result.meets_target is False
    assert result.total_smv == 6.4


def test_a_balanced_line_is_left_alone() -> None:
    result = balance(ops(2, 2, 2), workers=3, current=[["op-1"], ["op-2"], ["op-3"]])
    assert result.moved_operation_ids == ()
    assert stations(result.after) == stations(result.before)


def test_station_numbers_follow_the_current_layout() -> None:
    result = balance(ops(1, 2, 3, 1), workers=3, current=[["op-3"], ["op-2"], ["op-1", "op-4"]])
    assert stations(result.after) == [(("op-3",), 1), (("op-2",), 1), (("op-1", "op-4"), 1)]


def test_target_is_reported() -> None:
    assert balance(ops(1, 1), workers=2, target_per_hour=60).meets_target is True
    assert balance(ops(1, 1), workers=2, target_per_hour=61).meets_target is False
    assert balance(ops(1, 1), workers=2).meets_target is None
    # 54.97 an hour shows as 55.0, but it does not meet a target of 55.
    just_short = balance(ops(1.0915), workers=1, target_per_hour=55)
    assert (just_short.after.pieces_per_hour, just_short.meets_target) == (55.0, False)


def test_same_request_same_plan() -> None:
    spec, operations = sample()
    first = balance(operations, 6)
    for _ in range(3):
        again = balance(operations, 6)
        assert stations(again.after) == stations(first.after)
        assert again.moved_operation_ids == first.moved_operation_ids


def test_simple_layout_when_the_current_one_is_unknown() -> None:
    assert simple_layout(ops(1, 1, 1, 1, 1), 2) == ([["op-1", "op-2", "op-3"], ["op-4", "op-5"]], [1, 1])
    # More people than jobs: the spare ones go to the slowest station.
    assert simple_layout(ops(1, 3), 4) == ([["op-1"], ["op-2"]], [1, 3])
    result = balance(ops(1, 3), workers=4)
    assert result.before_source == "simple"
    assert result.after.cycle_time_min == 1.0


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"operations": []}, "at least one operation"),
        ({"operations": ops(1, 1)[:1] * 2}, "unique"),
        ({"operations": ops(1, 0)}, "SMV above 0"),
        ({"operations": ops(1, 0.0001)}, "too small"),
        ({"workers": 0}, "at least 1 worker"),
        ({"target_per_hour": 0}, "target_per_hour"),
        ({"precedence": [("op-1", "op-9")]}, r"unknown operations: \['op-9'\]"),
        ({"precedence": [("op-1", "op-1")]}, "two different operations"),
        ({"precedence": [("op-1", "op-2"), ("op-2", "op-1")], "workers": 2}, None),  # must share a station
        ({"precedence": [("op-1", "op-2"), ("op-2", "op-3"), ("op-3", "op-1")]}, "loop"),
        ({"current": [["op-1"], ["op-2"]]}, "every operation exactly once"),
        ({"current": [["op-1", "op-2"], ["op-3"], []]}, "no empty station"),
        ({"current": [["op-1", "op-2", "op-3"]], "current_workers": [0]}, "at least 1 worker"),
        ({"current": [["op-1", "op-2", "op-3"]], "current_workers": [2]}, "has 2 workers, but the line has 3"),
        (
            {"current": [["op-1", "op-2"], ["op-3"]], "current_workers": [2, 1]},
            r"Station\(s\) \[1\].*different machines",
        ),
        (
            {"current": [["op-1", "op-3"], ["op-2"]], "workers": 2, "precedence": [("op-1", "op-2"), ("op-2", "op-3")]},
            "breaks the precedence rules: op-2 → op-3",
        ),
    ],
)
def test_bad_requests_are_explained(kwargs: dict, message: str | None) -> None:
    args = {"operations": ops(1, 1, 1), "workers": 3} | kwargs
    if message is None:  # two jobs that must share a station is fine, not an error
        assert balance(**args).after.cycle_time_min == 2.0
        return
    with pytest.raises(LinePlanError, match=message):
        balance(**args)


# --- explanation ----------------------------------------------------------------------------


@pytest.fixture
def sample_result():
    spec, operations = sample()
    result = balance(
        operations,
        spec["workers"],
        target_per_hour=spec["target_per_hour"],
        precedence=[tuple(p) for p in spec["precedence"]],
        current=spec["current"]["stations"],
    )
    return result, operations


def test_template_names_the_bottleneck_and_the_change(sample_result) -> None:
    result, operations = sample_result
    text = template(result, {op.id: op.name for op in operations})

    assert text == (
        "Before, Sleeve attach at station 4 held the line back at 1.65 minutes a piece, so the line made "
        "about 36 an hour. The new plan moves Collar attach, Side seam and Label attach to share the work more "
        "evenly. Also, station 3 gets 2 people. Placket set is now the slowest job, at 1.13 minutes a piece, so "
        "output goes from about 36 to 53 an hour with the same 6 people. That is still short of the target of 55 "
        "an hour."
    )


def test_template_mentions_extra_people_and_a_line_that_is_already_balanced() -> None:
    shared = balance(ops(2.0, 0.5, 0.5), workers=4, current=[["op-1"], ["op-2"], ["op-3"]], current_workers=[1, 2, 1])
    names = {f"op-{i}": f"Job {i}" for i in range(1, 4)}
    text = template(shared, names)
    assert shared.moved_operation_ids == ()
    assert "The new plan: station 1 goes from 1 to 2 people and station 2 goes from 2 to 1 person." in text

    even = balance(ops(2, 2), workers=2, current=[["op-1"], ["op-2"]])
    assert "already as even as it can be" in template(even, {"op-1": "Job 1", "op-2": "Job 2"})


def test_gemini_gets_names_and_numbers_not_ids(sample_result) -> None:
    result, operations = sample_result
    seen = {}

    def fake(system: str, prompt: str) -> str:
        seen["system"], seen["prompt"] = system, prompt
        return "  Sleeve attach held the line back.  "

    text, model = explain(result, operations, generate=fake, model="test-model")

    assert text == "Sleeve attach held the line back."
    assert model == "test-model"
    assert "op-0" not in seen["prompt"]
    assert '"slowest_job": "Placket set"' in seen["prompt"]
    assert "Never name or judge individual workers" in seen["system"]


@pytest.mark.parametrize("failure", [RuntimeError("quota"), ""])
def test_gemini_failure_falls_back_to_the_template(sample_result, failure) -> None:
    result, operations = sample_result

    def fake(system: str, prompt: str) -> str:
        if isinstance(failure, Exception):
            raise failure
        return failure

    text, model = explain(result, operations, generate=fake)
    assert model is None
    assert text.startswith("Before, Sleeve attach at station 4")


def test_without_a_key_the_template_is_used(sample_result, monkeypatch) -> None:
    result, operations = sample_result
    monkeypatch.setattr(explain_module, "settings", dataclasses.replace(explain_module.settings, gemini_api_key=None))
    assert explain(result, operations) == (template(result, {op.id: op.name for op in operations}), None)


def test_long_answers_are_cut_at_a_sentence(sample_result) -> None:
    result, operations = sample_result
    text, _ = explain(result, operations, generate=lambda s, p: "A short sentence here. " * 50)
    assert len(text) <= explain_module.MAX_CHARS
    assert text.endswith("here.")
    text, _ = explain(result, operations, generate=lambda s, p: "word " * 500)
    assert len(text) <= explain_module.MAX_CHARS + 1
    assert text.endswith("word…")


def test_without_the_real_layout_the_words_do_not_claim_moves() -> None:
    result = balance(ops(1, 1, 3, 3), workers=2, target_per_hour=20)
    names = {f"op-{i}": f"Job {i}" for i in range(1, 5)}
    assert template(result, names) == (
        "With the jobs simply split in order, Job 3 would hold the line back at 6.00 minutes a piece, about 10 an "
        "hour. In the balanced plan Job 3 is the slowest job, at 4.00 minutes a piece, so the line makes about 15 "
        "an hour with 2 people. That is still short of the target of 20 an hour."
    )
    data = facts(result, names)
    assert data["jobs_that_move"] is None
    assert data["before_is"].startswith("a simple split")


def test_facts_cover_before_after_and_moves(sample_result) -> None:
    result, operations = sample_result
    data = facts(result, {op.id: op.name for op in operations})
    assert data["before"]["pieces_per_hour"] == 36
    assert data["after"]["pieces_per_hour"] == 53
    assert data["jobs_that_move"] == ["Collar attach", "Side seam", "Label attach"]
    assert data["before"]["stations"][3] == {
        "station": 4,
        "jobs": ["Sleeve attach", "Side seam"],
        "people": 1,
        "minutes_per_piece": 1.65,
    }
