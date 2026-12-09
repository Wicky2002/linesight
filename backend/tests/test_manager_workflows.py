"""The five cross-module workflows: cause finder, rebalance, shipment risk, study planning, replay."""

from datetime import date, timedelta

import pytest

from app.agents import runtime
from app.db import MemoryStore, factory_today, factory_yesterday
from app.insights import add_working_days, output, shipment, study_tasks, working_days_between
from app.insights.causes import find_causes
from app.workflows import dry_run
from app.workflows.schema import Workflow
from tests.conftest import bearer


def wf(**kw) -> Workflow:
    return Workflow.model_validate({"name": "t", **kw})


def save(store: MemoryStore, wid: str, w: Workflow) -> None:
    store.set("workflows", wid, {"workflow": w.model_dump(), "status": "active", "request": wid})


REBALANCE = {
    "trigger": {"type": "event", "event": "output.logged"},
    "conditions": [{"metric": "output_vs_target", "op": "<", "value": 80, "hours": 2}],
    "actions": [{"tool": "rebalance_line"}],
}


# --- working days -------------------------------------------------------------------------------


def test_working_days_skip_sunday() -> None:
    sat = date(2026, 12, 12)
    assert add_working_days(sat, 1) == date(2026, 12, 14)
    assert working_days_between(sat, date(2026, 12, 14)) == 1


# --- 1. cause finder ----------------------------------------------------------------------------


def test_cause_finder_joins_quality_time_study_and_plan(store) -> None:
    found = find_causes(store, "L1", factory_yesterday())
    assert found["status"] == "ok" and found["operation_id"] == "op-02"
    assert {e["source"] for e in found["evidence"]} >= {"quality", "time_study", "line_plan"}
    top = found["causes"][0]
    assert top["cause"] == "rushing"
    assert "faster than its standard" in top["title"] and "Retrain" in top["suggestion"]


def test_cause_finder_without_a_study_says_so(store) -> None:
    store._data["time_studies"].clear()
    found = find_causes(store, "L1", factory_yesterday())
    assert "no_time_study" in [c["cause"] for c in found["causes"]]


def test_cause_finder_on_a_clean_day(store) -> None:
    assert find_causes(store, "L1", "2020-01-01")["status"] != "ok"


def test_causes_api(client) -> None:
    r = client.get("/insights/causes", params={"line_id": "L1"})
    assert r.status_code == 200 and r.json()["operation_id"] == "op-02"
    assert client.get("/insights/causes", params={"line_id": "L1"}, headers=bearer("inspector")).status_code == 403
    assert client.get("/insights/causes", params={"line_id": "L9"}).status_code == 404


def test_find_cause_workflow_messages_the_supervisor(store) -> None:
    save(
        store,
        "wf-why",
        wf(
            trigger={"type": "event", "event": "inspection.completed"},
            actions=[{"tool": "find_cause", "to_role": "supervisor"}],
        ),
    )
    run = runtime.run_workflow(store, "wf-why", day=factory_yesterday(), engine="direct")
    bodies = [store.get("messages", m)["body"] for m in run["message_ids"]]
    assert any("Collar attach" in b for b in bodies)
    again = runtime.run_workflow(store, "wf-why", day=factory_yesterday(), engine="direct")
    assert len(store.query("messages")) == len({m for m in run["message_ids"] + again["message_ids"]})


def test_condition_less_find_cause_fires_only_on_failed_pieces(store) -> None:
    w = wf(trigger={"type": "event", "event": "inspection.completed"}, actions=[{"tool": "find_cause"}])
    r = dry_run.run(w, store, factory_yesterday())
    failed = [
        i for i in store.query("inspections", where=[("date", "==", factory_yesterday())]) if i["result"] == "fail"
    ]
    assert len(r["fired"]) == len(failed)


# --- 2. hourly output + rebalance ---------------------------------------------------------------


def test_output_vs_target_needs_every_hour(store) -> None:
    day = factory_today()
    output.record_output(store, "L1", day, 8, 40, "u-sup-l1")
    r = output.output_vs_target(store, "L1", day, hours=2)
    assert r["pct_of_target"] is None and "not recorded" in r["reason"]
    output.record_output(store, "L1", day, 9, 44, "u-sup-l1")
    r = output.output_vs_target(store, "L1", day, hours=2)
    assert r["per_hour"] == 42 and r["pct_of_target"] == 70.0


def test_recording_an_hour_again_replaces_it(store) -> None:
    day = factory_today()
    output.record_output(store, "L1", day, 8, 40, "u")
    output.record_output(store, "L1", day, 8, 50, "u")
    assert output.hourly(store, "L1", day) == {8: 50}


def test_rebalance_needs_an_output_condition() -> None:
    with pytest.raises(ValueError):
        wf(trigger={"type": "event", "event": "output.logged"}, actions=[{"tool": "rebalance_line"}])
    with pytest.raises(ValueError):  # only on output or a schedule
        wf(
            trigger={"type": "event", "event": "batch.measured"},
            conditions=[{"metric": "output_vs_target", "op": "<", "value": 80}],
            actions=[{"tool": "rebalance_line"}],
        )


def test_dry_run_fires_once_when_output_drops(store) -> None:
    r = dry_run.run(wf(**REBALANCE), store, factory_yesterday())
    assert [f["line_id"] for f in r["fired"]] == ["L1"]
    assert "of target" in r["fired"][0]["reason"]


def test_rebalance_drafts_a_plan_and_waits_for_approval(store, client) -> None:
    save(store, "wf-rebal", wf(**REBALANCE))
    run = runtime.run_workflow(store, "wf-rebal", day=factory_yesterday(), engine="direct")
    assert run["status"] == "waiting_approval"
    ap = store.get("approvals", run["approval_ids"][0])
    plan_id = ap["details"]["line_plan_id"]
    plan = store.get("line_plans", plan_id)
    assert plan["status"] == "draft" and plan["source"] == "workflow"
    assert plan["smv_sources"]["op-02"].startswith("time study")
    # running again does not draft a second plan
    runtime.run_workflow(store, "wf-rebal", day=factory_yesterday(), engine="direct")
    assert len([p for p in store.query("line_plans") if p.get("source") == "workflow"]) == 1

    r = client.post(f"/approvals/{ap['id']}/decide", json={"decision": "approve"})
    assert r.status_code == 200, r.text
    assert store.get("line_plans", plan_id)["status"] == "approved"


def test_rejecting_the_approval_rejects_the_draft(store, client) -> None:
    save(store, "wf-rebal", wf(**REBALANCE))
    run = runtime.run_workflow(store, "wf-rebal", day=factory_yesterday(), engine="direct")
    ap = store.get("approvals", run["approval_ids"][0])
    assert client.post(f"/approvals/{ap['id']}/decide", json={"decision": "reject"}).status_code == 200
    assert store.get("line_plans", ap["details"]["line_plan_id"])["status"] == "rejected"


def test_output_api(client, store) -> None:
    r = client.post("/output", json={"line_id": "L1", "hour": 9, "pieces": 41}, headers=bearer("supervisor"))
    assert r.status_code == 200, r.text
    assert r.json()["vs_target"]["pct_of_target"] is not None
    assert (
        client.post("/output", json={"line_id": "L1", "hour": 9, "pieces": 41}, headers=bearer("inspector")).status_code
        == 403
    )
    assert client.post("/output", json={"line_id": "L1", "hour": 3, "pieces": 41}).status_code == 422
    rows = client.get("/output").json()
    assert {row["line_id"] for row in rows} == {"L1", "L2"}
    assert [a["action"] for a in store.query("audit_log") if a["action"] == "output.recorded"]


def test_supervisor_records_only_their_own_line(client, store) -> None:
    store.set("users", "t-supervisor", {"role": "supervisor", "line_id": "L2"})
    r = client.post("/output", json={"line_id": "L1", "hour": 9, "pieces": 41}, headers=bearer("supervisor"))
    assert r.status_code == 403


# --- 3. shipment risk ---------------------------------------------------------------------------


def test_falling_pass_rate_makes_the_order_late(store) -> None:
    day = factory_today()
    f = shipment.forecast(store, store.get("orders", "ORD-7781"), day)
    assert f["trend"]["direction"] == "falling"
    assert f["risk"] in ("late", "tight")
    assert "falling" in f["why"]
    assert shipment.forecast(store, store.get("orders", "ORD-7802"), day)["risk"] == "on_track"


def test_finished_orders_are_on_track(store) -> None:
    order = {**store.get("orders", "ORD-7781"), "good_pieces_before": 10_000_000}
    f = shipment.forecast(store, order, factory_today())
    assert f["risk"] == "on_track" and f["remaining"] == 0


def test_check_shipments_warns_the_merchandiser_once_per_order(store) -> None:
    save(
        store,
        "wf-ship",
        wf(
            trigger={"type": "schedule", "time": "07:30"},
            actions=[{"tool": "check_shipments", "to_role": "merchandiser"}],
        ),
    )
    day = factory_today()
    run = runtime.run_workflow(store, "wf-ship", day=day, engine="direct")
    msgs = [store.get("messages", m) for m in run["message_ids"]]
    assert msgs and all("ORD-7781" in m["body"] for m in msgs)
    runtime.run_workflow(store, "wf-ship", day=day, engine="direct")
    assert len([m for m in store.query("messages") if "ORD-7781" in m["body"]]) == len(msgs)


def test_orders_api(client) -> None:
    body = {"id": "ORD-1", "style_id": "ST-1042", "quantity": 500, "due_date": "2030-01-01", "line_ids": ["L2"]}
    assert client.post("/orders", json=body, headers=bearer("inspector")).status_code == 403
    assert client.post("/orders", json=body, headers=bearer("merchandiser")).status_code == 200
    assert client.post("/orders", json={**body, "line_ids": ["L9"]}).status_code == 404
    ids = [f["order_id"] for f in client.get("/orders/forecast").json()]
    assert {"ORD-1", "ORD-7781"} <= set(ids)


# --- 4. time study planning ---------------------------------------------------------------------


def test_new_style_schedules_a_study_per_step(store) -> None:
    day = "2026-12-12"  # a Saturday: due Tuesday
    tasks = study_tasks.schedule(store, "ST-2001", "L2", day, 2, by="u")
    assert len(tasks) == 7 and {t["due_date"] for t in tasks} == {"2026-12-15"}
    assert study_tasks.schedule(store, "ST-2001", "L2", day, 2, by="u") == []  # idempotent


def test_recently_studied_steps_are_skipped(store) -> None:
    planned = study_tasks.plan_tasks(store, "ST-1042", "L1", factory_yesterday())
    assert "op-02" not in [t["operation_id"] for t in planned]


def test_a_new_study_closes_its_task(store) -> None:
    (task, *_) = study_tasks.schedule(store, "ST-2001", "L2", factory_today(), 2, by="u")
    study_tasks.close_for_study(
        store, {"id": "ts-x", "style_id": "ST-2001", "line_id": "L2", "operation_id": task["operation_id"]}
    )
    assert store.get("time_study_tasks", task["id"])["status"] == "done"


def test_style_change_api_runs_the_workflow(client, store) -> None:
    save(
        store,
        "wf-style",
        wf(trigger={"type": "event", "event": "style.started"}, actions=[{"tool": "schedule_time_studies", "days": 2}]),
    )
    r = client.put("/lines/L2/style", json={"style_id": "ST-2001"})
    assert r.status_code == 200, r.text
    assert store.get("lines", "L2")["current_style_id"] == "ST-2001"
    tasks = client.get("/time-study-tasks").json()
    assert len([t for t in tasks if t["style_id"] == "ST-2001"]) == 7
    assert client.put("/lines/L2/style", json={"style_id": "ST-2001"}).status_code == 409
    assert client.put("/lines/L2/style", json={"style_id": "ST-1042"}, headers=bearer("inspector")).status_code == 403


def test_study_tool_only_on_style_started() -> None:
    with pytest.raises(ValueError):
        wf(trigger={"type": "schedule", "time": "08:00"}, actions=[{"tool": "schedule_time_studies"}])


# --- 5. replay ----------------------------------------------------------------------------------


def test_replay_counts_fires_over_30_days(store) -> None:
    w = wf(**REBALANCE)
    r = dry_run.replay(w, store, 30)
    assert r["days"] == 30 and len(r["by_day"]) == 30
    assert r["to"] == factory_yesterday()
    assert r["fired_total"] == sum(b["fired"] for b in r["by_day"]) >= 2
    assert f"fired {r['fired_total']} time" in r["summary"]


def test_replay_on_an_empty_store_says_no_data() -> None:
    r = dry_run.replay(wf(**REBALANCE), MemoryStore(), 7, end="2026-12-09")
    assert r["fired_total"] == 0 and r["days_with_data"] == 0
    assert r["from"] == (date(2026, 12, 9) - timedelta(days=6)).isoformat()


def test_replay_sends_nothing(store) -> None:
    before = len(store.query("messages")), len(store.query("approvals"))
    w = wf(trigger={"type": "schedule", "time": "07:30"}, actions=[{"tool": "check_shipments"}])
    dry_run.replay(w, store, 10)
    assert (len(store.query("messages")), len(store.query("approvals"))) == before


def test_replay_api(client, store) -> None:
    save(store, "wf-rebal", wf(**REBALANCE))
    r = client.post("/workflows/wf-rebal/replay", json={"days": 14})
    assert r.status_code == 200, r.text
    assert len(r.json()["by_day"]) == 14
    assert client.post("/workflows/wf-rebal/replay", json={"days": 500}).status_code == 422
    assert client.post("/workflows/wf-rebal/replay", headers=bearer("supervisor")).status_code == 403
    assert any(a["action"] == "workflow.replayed" for a in store.query("audit_log"))


def test_styles_list(client) -> None:
    assert [s["id"] for s in client.get("/styles").json()] == ["ST-1042", "ST-2001"]


def test_seeded_examples_are_valid_drafts(store) -> None:
    seeded = [w for w in store.query("workflows") if w.get("source") == "seed"]
    assert len(seeded) == 4 and {w["status"] for w in seeded} == {"draft"}
    for w in seeded:
        assert dry_run.run(Workflow.model_validate(w["workflow"]), store, factory_yesterday())["summary"]
