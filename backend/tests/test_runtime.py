"""Workflow agent runtime (#14), approvals and the audit trail (#17). Engine "direct" (no LLM)."""

import dataclasses

import pytest

from app import gemini
from app.agents import runtime
from app.agents.tools import ToolBox
from app.db import factory_yesterday
from app.workflows.schema import Workflow
from tests.conftest import bearer
from tests.test_workflows import EXAMPLES

DEFECTS = EXAMPLES["If defects go above 3%, alert the supervisor"]["workflow"]
BATCH = EXAMPLES["If a batch fails final check, hold it and email the buyer"]["workflow"]
REPORT = EXAMPLES["Every morning at 8, send me a report of yesterday's lines"]["workflow"]


def _save(store, wf: dict, wid: str, status: str = "draft") -> str:
    store.set(
        "workflows",
        wid,
        {"workflow": Workflow.model_validate(wf).model_dump(), "summary": "", "status": status, "created_at": "x"},
    )
    return wid


def _limits(monkeypatch, **kw) -> None:
    monkeypatch.setattr(runtime, "settings", dataclasses.replace(runtime.settings, **kw))


def test_defect_workflow_sends_one_alert(client, store) -> None:
    wid = _save(store, DEFECTS, "wf-defects")
    r = client.post(f"/workflows/{wid}/run", json={})
    assert r.status_code == 200, r.text
    run = r.json()
    assert run["status"] == "done" and run["messages_sent"] == 1 and run["fired_count"] == 1
    msg = store.get("messages", run["message_ids"][0])
    assert msg["to_user_id"] == "u-sup-l1" and msg["status"] == "queued" and "Line 1" in msg["body"]
    tools = [c["tool"] for c in run["tool_calls"]]
    assert tools == ["send_alert"]
    # Every tool call is in the audit log, linked to the run and the manager who ran it.
    entries = [a for a in store.query("audit_log") if a["target"] == run["id"]]
    assert {a["action"] for a in entries} == {"tool.send_alert", "workflow.run"}
    assert all(a["by"] == "t-manager" for a in entries)


def test_hold_batch_waits_for_a_manager(client, store) -> None:
    wid = _save(store, BATCH, "wf-batch")
    run = client.post(f"/workflows/{wid}/run", json={}).json()
    assert run["status"] == "waiting_approval" and run["messages_sent"] == 0
    approvals = [store.get("approvals", a) for a in run["approval_ids"]]
    assert {(a["kind"], a["target"], a["status"]) for a in approvals} == {
        ("hold_batch", "B-102", "pending"),
        ("send_email", "B-102", "pending"),
    }
    assert store.get("batches", "B-102")["ship_decision"] == "pending"  # nothing happened yet

    hold = next(a for a in approvals if a["kind"] == "hold_batch")
    email = next(a for a in approvals if a["kind"] == "send_email")
    assert (
        client.post(
            f"/approvals/{hold['id']}/decide", json={"decision": "approve"}, headers=bearer("inspector")
        ).status_code
        == 403
    )

    r = client.post(f"/approvals/{hold['id']}/decide", json={"decision": "approve", "note": "ok"})
    assert r.status_code == 200 and r.json()["status"] == "approved"
    assert store.get("batches", "B-102")["ship_decision"] == "hold"
    assert store.get("workflow_runs", run["id"])["status"] == "waiting_approval"  # email still pending
    assert client.post(f"/approvals/{hold['id']}/decide", json={"decision": "reject"}).status_code == 409

    r = client.post(f"/approvals/{email['id']}/decide", json={"decision": "approve"})
    assert r.json()["outcome"]["emails_queued"] == 1
    assert store.get("workflow_runs", run["id"])["status"] == "done"
    actions = {a["action"] for a in store.query("audit_log")}
    assert {"tool.request_approval", "approval.approved"} <= actions


def test_rejecting_does_nothing(client, store) -> None:
    r = client.post("/approvals/ap-seed-1/decide", json={"decision": "reject", "note": "re-measure first"})
    assert r.json()["status"] == "rejected"
    assert store.get("batches", "B-102")["ship_decision"] == "pending"


def test_run_limit_stops_and_logs(client, store, monkeypatch) -> None:
    _limits(monkeypatch, max_runs_per_day=1)
    wid = _save(store, DEFECTS, "wf-defects")
    assert client.post(f"/workflows/{wid}/run", json={}).json()["status"] == "done"
    second = client.post(f"/workflows/{wid}/run", json={}).json()
    assert second["status"] == "blocked_limit" and "run limit" in second["summary"]
    logged = [a for a in store.query("audit_log") if a["action"] == "workflow.limit_reached"]
    assert logged[0]["details"]["limit"] == "runs_per_day"


def test_message_limit_stops_the_run(client, store, monkeypatch) -> None:
    _limits(monkeypatch, max_messages_per_run=0)
    wid = _save(store, REPORT, "wf-report")
    run = client.post(f"/workflows/{wid}/run", json={}).json()
    assert run["status"] == "stopped_limit" and run["messages_sent"] == 0
    assert "message limit" in run["stopped_reason"]
    assert any(a["action"] == "workflow.limit_reached" for a in store.query("audit_log"))


def test_report_workflow_sends_the_report(client, store) -> None:
    run = client.post(f"/workflows/{_save(store, REPORT, 'wf-report')}/run", json={}).json()
    msg = store.get("messages", run["message_ids"][0])
    assert msg["to_user_id"] == "u-manager" and "Line 1: defect rate 8.3%" in msg["body"]


def test_toolbox_guards_and_idempotency(store) -> None:
    wf = Workflow.model_validate(DEFECTS)
    box = ToolBox(store, workflow_id="w", workflow=wf, run_id="r1", max_messages=5)
    assert box.send_alert("supervisor", "Check line 1", "L1")["status"] == "queued"
    assert box.send_alert("supervisor", "Check line 1 again", "L1")["status"] == "already_sent"
    assert box.send_alert("merchandiser", "Hello", "L1")["status"] == "refused"  # not in this workflow
    assert box.request_approval("hold_batch", "B-102", "Hold it")["status"] == "refused"  # not in this workflow
    assert box.request_approval("fire_people", "x", "no")["status"] == "refused"
    assert box.messages_sent == 1


def test_rerunning_does_not_repeat_alerts(client, store) -> None:
    wid = _save(store, DEFECTS, "wf-defects")
    first = client.post(f"/workflows/{wid}/run", json={}).json()
    for _ in range(2):
        again = client.post(f"/workflows/{wid}/run", json={}).json()
        assert again["status"] == "done" and again["messages_sent"] == 0
        assert "already done" in again["summary"]
    assert len(store.query("messages")) == 1 == first["messages_sent"]


def test_rerunning_does_not_repeat_approvals(client, store) -> None:
    wid = _save(store, BATCH, "wf-batch")
    first = client.post(f"/workflows/{wid}/run", json={}).json()
    second = client.post(f"/workflows/{wid}/run", json={}).json()
    third = client.post(f"/workflows/{wid}/run", json={}).json()
    assert sorted(second["approval_ids"]) == sorted(third["approval_ids"]) == sorted(first["approval_ids"])
    mine = [a for a in store.query("approvals") if a.get("workflow_id") == wid]
    assert len(mine) == 2  # one hold + one email for B-102, not six

    # Deciding them finishes every run that was waiting on them.
    for ap_id in first["approval_ids"]:
        assert client.post(f"/approvals/{ap_id}/decide", json={"decision": "approve"}).status_code == 200
    for run in (first, second, third):
        assert store.get("workflow_runs", run["id"])["status"] == "done"

    # Once decided they are not asked for again.
    fourth = client.post(f"/workflows/{wid}/run", json={}).json()
    assert fourth["status"] == "done" and fourth["approval_ids"] == []
    assert len([a for a in store.query("approvals") if a.get("workflow_id") == wid]) == 2


def test_event_and_manual_runs_share_the_same_alert(store) -> None:
    from app.workflows import dry_run

    wf = Workflow.model_validate(DEFECTS)
    fired = dry_run.run(wf, store, factory_yesterday())["fired"]
    assert len(fired) == 1
    kw = {"workflow_id": "w", "workflow": wf, "max_messages": 5, "day": factory_yesterday(), "fired": fired}
    event = ToolBox(store, run_id="r-event", **kw)
    manual = ToolBox(store, run_id="r-manual", **kw)
    assert event.send_alert("supervisor", "Line 1 is over 3%", "L1")["status"] == "queued"
    assert manual.send_alert("supervisor", "Line 1 is over 3%", "L1")["status"] == "already_sent"


def test_approval_target_is_cleaned_up(store) -> None:
    wf = Workflow.model_validate(BATCH)
    box = ToolBox(store, workflow_id="w", workflow=wf, run_id="r1", max_messages=5)
    ids = {
        box.request_approval("hold_batch", spelled, "Hold it")["approval_id"]
        for spelled in ("B-102", "batch B-102", "b-102.", "Batch: B-102")
    }
    assert len(ids) == 1 and store.get("approvals", ids.pop())["target"] == "B-102"
    email = box.request_approval("send_email", "batch B-102", "Email buyer", {"to_role": "merchandiser"})
    assert store.get("approvals", email["approval_id"])["target"] == "B-102"


def test_double_click_carries_out_once(client, store) -> None:
    from concurrent.futures import ThreadPoolExecutor

    wid = _save(store, BATCH, "wf-batch")
    run = client.post(f"/workflows/{wid}/run", json={}).json()
    email = next(a for a in run["approval_ids"] if store.get("approvals", a)["kind"] == "send_email")
    with ThreadPoolExecutor(4) as pool:
        codes = list(
            pool.map(
                lambda _: client.post(f"/approvals/{email}/decide", json={"decision": "approve"}).status_code,
                range(4),
            )
        )
    assert sorted(codes) == [200, 409, 409, 409]
    assert len([m for m in store.query("messages") if m.get("approval_id") == email]) == 1


def test_failed_approval_goes_back_to_pending(client, store) -> None:
    store.set("approvals", "ap-gone", {"kind": "hold_batch", "target": "B-999", "status": "pending"})
    assert client.post("/approvals/ap-gone/decide", json={"decision": "approve"}).status_code == 409
    assert store.get("approvals", "ap-gone")["status"] == "pending"


def test_active_workflow_runs_when_an_inspection_is_saved(client, store, monkeypatch) -> None:
    _save(store, DEFECTS, "wf-live", status="active")
    _save(store, DEFECTS, "wf-paused", status="paused")
    answer = {
        "photo_usable": True,
        "same_garment_view": True,
        "confidence": 0.9,
        "notes": "",
        "defects": [
            {
                "type": "stain",
                "description": "mark",
                "box_2d": [1, 2, 3, 4],
                "severity": "major",
                "likely_operation_id": "op-05",
                "confidence": 0.8,
            }
        ],
    }
    monkeypatch.setattr(gemini, "generate_json", lambda *a, **k: answer)
    monkeypatch.setattr(gemini, "image_part", lambda data, mime, **k: "img")
    from tests.test_quality import _png

    r = client.post(
        "/quality/check",
        files={"piece": ("p.png", _png(True), "image/png"), "golden": ("g.png", _png(True), "image/png")},
        data={"style_id": "ST-1042", "line_id": "L1"},
        headers=bearer("inspector"),
    )
    assert r.status_code == 200
    runs = store.query("workflow_runs")
    assert [r_["workflow_id"] for r_ in runs] == ["wf-live"]  # the paused one did not run
    assert runs[0]["trigger_id"] == r.json()["id"] and runs[0]["messages_sent"] == 1


def test_adk_failure_falls_back_to_direct(store) -> None:
    # No GEMINI_API_KEY in tests, so the ADK agent cannot start: the plain executor must still act.
    _save(store, DEFECTS, "wf-defects")
    run = runtime.run_workflow(store, "wf-defects", day=factory_yesterday(), engine="adk")
    assert run["status"] == "done" and run["messages_sent"] == 1
    assert "ADK agent failed" in run["engine_error"]


def test_adk_agent_has_exactly_four_tools(store, monkeypatch) -> None:
    from google import genai

    from app.agents.adk_agent import build_agent

    monkeypatch.setattr(gemini, "new_client", lambda: genai.Client(api_key="test-not-used"))
    box = ToolBox(store, workflow_id="w", workflow=Workflow.model_validate(DEFECTS), run_id="r", max_messages=5)
    agent = build_agent(box)
    names = sorted(getattr(t, "__name__", getattr(t, "name", "")) for t in agent.tools)
    assert names == ["make_report", "read_line_data", "request_approval", "send_alert"]


@pytest.mark.parametrize("action", ["activate", "pause"])
def test_activate_and_pause(client, store, action) -> None:
    wid = _save(store, DEFECTS, "wf-x")
    r = client.post(f"/workflows/{wid}/{action}")
    assert r.json()["status"] == ("active" if action == "activate" else "paused")


def test_audit_endpoint_filters(client, store) -> None:
    client.post(f"/workflows/{_save(store, DEFECTS, 'wf-a')}/run", json={})
    all_entries = client.get("/audit").json()
    assert all_entries and all_entries[0]["created_at"] >= all_entries[-1]["created_at"]
    only = client.get("/audit", params={"action": "workflow.run"}).json()
    assert only and {e["action"] for e in only} == {"workflow.run"}
