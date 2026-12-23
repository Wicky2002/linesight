"""GET /dashboard/summary (#23): real seed numbers, and it moves when a new inspection is saved."""

from __future__ import annotations

from app.db import factory_yesterday, now_iso
from tests.conftest import bearer


def test_trends_say_when_output_is_the_seeded_sample(client, store) -> None:
    assert client.get("/dashboard/trends?days=14").json()["sample_output"] is True
    for log in store.query("output_logs"):
        store.set("output_logs", log["id"], {**log, "source": None})
    assert client.get("/dashboard/trends?days=14").json()["sample_output"] is False


def test_summary_from_seed_data(client) -> None:
    day = factory_yesterday()
    body = client.get(f"/dashboard/summary?date={day}").json()
    assert body["date"] == day
    assert [ln["line_id"] for ln in body["lines"]] == ["L1", "L2"]
    l1 = body["lines"][0]
    # yesterday's hourly counts: 52, 55, 54, 50, 44, 43, 46, 53
    assert l1["output_source"] == "counter" and l1["pieces_today"] == 397 and l1["hours_counted"] == 8
    assert l1["pieces_per_hour"] == 49.6 and l1["planned_pieces_per_hour"] == 54
    assert l1["target_per_hour"] == 60 and 0 < l1["efficiency"] <= 1
    assert l1["bottleneck_operation"] == "Placket set"
    assert l1["inspections"] > 0 and l1["defect_rate"] is not None
    assert l1["top_defect"] and l1["top_defect_operation"]
    assert isinstance(body["pending_approvals"], int)


def test_a_new_inspection_changes_the_numbers(client, store) -> None:
    day = factory_yesterday()
    before = client.get(f"/dashboard/summary?date={day}").json()["lines"][1]
    store.add(
        "inspections",
        {
            "line_id": "L2",
            "style_id": "ST-1042",
            "date": day,
            "created_at": now_iso(),
            "result": "fail",
            "defects": [{"type": "stain", "severity": "major", "likely_operation_id": "op-07"}],
        },
    )
    after = client.get(f"/dashboard/summary?date={day}").json()["lines"][1]
    assert after["inspections"] == before["inspections"] + 1
    assert after["failed"] == before["failed"] + 1


def test_any_role_can_read_it_but_not_anonymous(client, anon) -> None:
    assert client.get("/dashboard/summary", headers=bearer("inspector")).status_code == 200
    assert anon.get("/dashboard/summary").status_code == 401
    assert client.get("/dashboard/summary?date=yesterday").status_code == 422


def test_without_counts_output_comes_from_the_plan(client) -> None:
    l1 = client.get("/dashboard/summary?date=2020-01-06").json()["lines"][0]
    assert l1["output_source"] == "plan" and l1["pieces_per_hour"] == 54 and l1["pieces_today"] is None


def test_trends_for_charts(client) -> None:
    r = client.get("/dashboard/trends", params={"days": 14, "end": factory_yesterday()})
    assert r.status_code == 200, r.text
    body = r.json()
    assert len(body["series"]) == 14 and body["series"][-1]["date"] == factory_yesterday()
    assert body["lines"] == ["L1", "L2"] and body["target_per_hour"]["L1"] == 60
    last = body["series"][-1]["lines"]["L1"]
    assert last["pieces"] == 397 and last["inspections"] == 36
    cur, prev = body["totals"]["current"], body["totals"]["previous"]
    assert cur["pieces"] > 0 and prev["pieces"] > 0
    assert cur["pieces"] == sum(ln["pieces"] for ln in body["totals"]["by_line"].values())
    assert prev["pieces"] == sum(ln["pieces"] for ln in body["totals"]["previous_by_line"].values())
    assert body["defects_by_type"][0]["count"] >= body["defects_by_type"][-1]["count"]
    assert any(f["name"] == "Collar attach" for f in body["failures_by_operation"])
    assert client.get("/dashboard/trends", params={"days": 365}).status_code == 422
