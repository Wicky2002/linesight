"""AQL batch inspection (ISO 2859-1) and the two newer workflow conditions: repeat defects and
defect rate over the last N hours."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.measurement import aql
from app.workflows import dry_run
from app.workflows.schema import Workflow
from tests.conftest import bearer
from tests.test_measurement_api import POLO, check, gemini  # noqa: F401  (fixture)

# --- the sampling table -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("lot", "level", "n", "ac", "re"),
    [
        (1000, "2.5", 80, 5, 6),  # the classic apparel example: lot 501-1200 -> J, n=80
        (1000, "4.0", 80, 7, 8),
        (500, "2.5", 50, 3, 4),  # H
        (150, "2.5", 20, 1, 2),  # F
        (150, "4.0", 20, 2, 3),
        (30, "2.5", 5, 0, 1),  # D has an up arrow for 2.5: use C's plan
        (60, "2.5", 20, 1, 2),  # E has a down arrow for 2.5: use F's plan
        (200_000, "2.5", 500, 21, 22),  # P points up to N
        (5000, "6.5", 200, 21, 22),  # L
        (5, "4.0", 3, 0, 1),  # A points down to B
    ],
)
def test_plans_match_the_standard(lot, level, n, ac, re) -> None:
    p = aql.plan_for(lot, level)
    assert (p.sample_size, p.accept, p.reject) == (n, ac, re)


def test_code_letters() -> None:
    assert [aql.code_letter(x) for x in (8, 9, 50, 51, 280, 281, 1200, 500_001)] == list("ABDEGHJQ")


def test_judging_a_lot() -> None:
    s = aql.judge(280, 10, 1, 0)  # G: n=32, major 2/3, minor 3/4
    assert s.verdict == "continue" and s.more_to_check == 22 and "22 more" in s.message
    assert aql.judge(280, 12, 3, 0).verdict == "reject"  # reached Re for major before the sample was done
    assert aql.judge(280, 32, 2, 3).verdict == "accept"
    assert aql.judge(280, 32, 0, 4).verdict == "reject"
    small = aql.judge(4, 0, 0, 0)  # plan is bigger than the lot: check every piece
    assert small.sample_size == 4


def test_garment_severity() -> None:
    row = {"spec_cm": 57.0, "tolerance_cm": 1.0, "result": "fail"}
    assert aql.classify([{**row, "value_cm": 58.4}]) == "minor"  # 0.4 cm past tolerance
    assert aql.classify([{**row, "value_cm": 59.0}]) == "major"  # 1.0 cm past
    assert aql.classify([{**row, "value_cm": 57.5, "result": "pass"}]) == "none"
    assert aql.classify([], visual="major") == "major"


def test_aql_plan_endpoint(client) -> None:
    r = client.get("/aql/plan", params={"lot_size": 1000}, headers=bearer("inspector"))
    assert r.status_code == 200
    body = r.json()
    assert body["code_letter"] == "J" and body["sample_size"] == 80
    assert body["major"]["accept"] == 5 and body["minor"]["accept"] == 7
    assert (
        client.get("/aql/plan", params={"lot_size": 1000, "aql_major": "9"}, headers=bearer("inspector")).status_code
        == 422
    )


def test_a_lot_size_on_the_check_judges_the_batch_by_aql(client, store, gemini, monkeypatch) -> None:  # noqa: F811
    from app.agents import runtime

    events = []
    monkeypatch.setattr(runtime, "trigger_event", lambda s, event, target, by=None: events.append((event, target)))
    # Lot of 25 -> C: major 2.5 is 0/1 with n=5, minor 4.0 points up to B (0/1, n=3); sample 5.
    first = check(client, batch="B-AQL", lot_size="25").json()["batch"]
    assert first["aql"]["sample_size"] == 5 and first["status"] == "measuring"
    assert "4 more" in first["aql"]["message"]
    narrow = {**POLO, "chest_width": 52.0}  # 2 cm under: 1 cm past tolerance -> major
    gemini(narrow)
    second = check(client, narrow, batch="B-AQL").json()
    assert second["severity"] == "major"
    batch = second["batch"]
    assert batch["majors"] == 1 and batch["status"] == "fail"  # Re=1: rejected straight away
    assert events == [("batch.measured", "B-AQL")]


def test_a_batch_without_a_lot_keeps_the_pass_rate_rule(client, gemini) -> None:  # noqa: F811
    batch = check(client, batch="B-PR").json()["batch"]
    assert "aql" not in batch and batch["sample_size"] == 5


def test_seeded_aql_batch_says_how_many_more(client) -> None:
    b = client.get("/batches/B-104", headers=bearer("manager")).json()
    assert b["status"] == "measuring" and b["aql"]["more_to_check"] == 18


# --- workflow conditions --------------------------------------------------------------------------


def _wf(conditions: list[dict]) -> Workflow:
    return Workflow.model_validate(
        {
            "name": "t",
            "trigger": {"type": "event", "event": "inspection.completed"},
            "conditions": conditions,
            "actions": [{"tool": "create_ticket"}],
        }
    )


def _ins(store, n: int, result: str, defect: str | None, op: str | None, minute: int, line: str = "L1") -> None:
    store.set(
        "inspections",
        f"in-t{n}",
        {
            "line_id": line,
            "style_id": "ST-1042",
            "date": "2026-01-05",
            "result": result,
            "defects": [{"type": defect, "severity": "major"}] if defect else [],
            "likely_operation_id": op,
            "created_at": f"2026-01-05T{8 + minute // 60:02d}:{minute % 60:02d}:00+05:30",
        },
    )


def test_schema_for_the_new_conditions() -> None:
    wf = _wf([{"metric": "repeat_defect", "op": ">", "value": 3}])
    assert wf.conditions[0].op == ">=" and wf.conditions[0].hours is None
    assert "inspections" in wf.reads
    with pytest.raises(ValidationError):
        _wf([{"metric": "repeat_defect", "op": ">=", "value": 1}])
    with pytest.raises(ValidationError):
        Workflow.model_validate(
            {
                "name": "t",
                "trigger": {"type": "event", "event": "batch.measured"},
                "conditions": [{"metric": "repeat_defect", "op": ">=", "value": 3}],
                "actions": [{"tool": "create_ticket"}],
            }
        )
    assert _wf([{"metric": "defect_rate", "op": ">", "value": 3, "hours": 1}]).conditions[0].hours == 1


def test_same_defect_three_times_in_a_row_fires_once(store) -> None:
    for n, (res, d, op) in enumerate(
        [
            ("fail", "skipped_stitch", "op-3"),
            ("pass", None, None),  # a good piece in between does not break the run
            ("fail", "skipped_stitch", "op-3"),
            ("fail", "skipped_stitch", "op-3"),  # 3rd in a row -> fires
            ("fail", "skipped_stitch", "op-3"),  # still the same run: no second ticket
            ("fail", "stain", "op-5"),  # breaks the run
        ]
    ):
        _ins(store, n, res, d, op, minute=n * 5)
    r = dry_run.run(_wf([{"metric": "repeat_defect", "op": ">=", "value": 3}]), store, "2026-01-05")
    assert len(r["fired"]) == 1
    f = r["fired"][0]
    assert f["trigger_id"] == "in-t3"
    assert "3 failed pieces in a row with skipped stitch from op-3" in f["reason"]


def test_defect_rate_over_the_last_hour(store) -> None:
    # 08:00-08:50: 10 good pieces; then 09:40-10:20 five pieces, 3 failed.
    n = 0
    for m in range(0, 60, 6):
        _ins(store, n, "pass", None, None, minute=m)
        n += 1
    for i, m in enumerate(range(100, 141, 10)):
        _ins(store, n, "fail" if i < 3 else "pass", "stain" if i < 3 else None, "op-5", minute=m)
        n += 1
    day = "2026-01-05"
    hourly = dry_run.run(_wf([{"metric": "defect_rate", "op": ">", "value": 30, "hours": 1}]), store, day)
    whole_day = dry_run.run(_wf([{"metric": "defect_rate", "op": ">", "value": 30}]), store, day)
    assert len(hourly["fired"]) == 1 and "over the last 1 h" in hourly["fired"][0]["reason"]
    assert whole_day["fired"] == []  # 3 of 15 all day = 20%


# --- edge snapping and uncertainty ----------------------------------------------------------------


def _off_by(sizes: dict, shift_cm: float):
    """A Gemini that puts the chest and body-length ends `shift_cm` outside the real edges."""
    from tests.test_points import polo_points_cm, to_norm

    truth = polo_points_cm(sizes)

    def call(_image, names):
        out = []
        for n in names:
            (x1, y1), (x2, y2) = truth[n]
            if n == "chest_width":
                p1, p2 = (x1 - shift_cm, y1), (x2 + shift_cm, y2)
            elif n == "body_length":
                p1, p2 = (x1, y1 - shift_cm), (x2, y2 + shift_cm)
            else:
                p1, p2 = (x1, y1), (x2, y2)
            out.append({"name": n, "p1": to_norm(p1), "p2": to_norm(p2), "confidence": 0.9, "unclear": False})
        return {"garment_found": True, "measurements": out}

    return call


def test_snapping_fixes_points_placed_a_centimetre_off() -> None:
    from app.measurement.points import measure_garment
    from tests.test_points import polo_photo

    r = measure_garment(polo_photo(POLO), gemini_caller=_off_by(POLO, 1.0))
    got = {m.name: m for m in r.points.measurements}
    for name in ("chest_width", "body_length"):
        m = got[name]
        assert m.gemini_length_cm == pytest.approx(POLO[name] + 2.0, abs=0.2)
        assert m.length_cm == pytest.approx(POLO[name], abs=0.4)
        assert m.snapped == (True, True)
        assert 0 < m.uncertainty_cm < 0.8
    # The sleeve's shoulder end is a seam inside the garment, not an edge: that end is left alone, wider band.
    sleeve = got["sleeve_length"]
    assert sleeve.snapped == (False, True) and sleeve.uncertainty_cm > got["chest_width"].uncertainty_cm


def test_snap_ignores_a_thin_printed_line() -> None:
    import numpy as np

    from app.measurement import snap

    img = np.full((200, 400, 3), 255, np.uint8)
    img[:, 210:212] = 0  # a 2 px line on white: same colour either side
    s = snap.snap_point(img, (200.0, 100.0), (50.0, 100.0), px_per_cm=20, confidence=0.9)
    assert s.edge_strength == 0 and s.point_px == (200.0, 100.0)
    img[:, :215] = (90, 70, 160)  # now a garment ends at x=215
    s = snap.snap_point(img, (200.0, 100.0), (50.0, 100.0), px_per_cm=20, confidence=0.9)
    assert s.edge_strength > 0 and abs(s.point_px[0] - 215) < 2


def test_a_value_too_close_to_the_limit_goes_to_a_person(client, gemini) -> None:  # noqa: F811
    from app.measurement import snap

    assert snap.crosses_limit(55.9, 57.0, 1.0, 0.3)
    assert not snap.crosses_limit(57.4, 57.0, 1.0, 0.3)
    edge = {**POLO, "chest_width": 55.0}  # exactly on the limit of 54 ± 1
    gemini(edge)
    body = check(client, edge, batch="B-EDGE").json()
    chest = next(m for m in body["measurements"] if m["point"] == "chest_width")
    assert chest["too_close"] and chest["result"] == "check_by_hand"
    assert body["result"] == "check_by_hand"
    assert any("too close" in r for r in body["reasons"])
