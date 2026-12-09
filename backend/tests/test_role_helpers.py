"""Role helpers and the coordinator (#15). Engine "direct" unless a test says otherwise."""

from __future__ import annotations

import dataclasses

import pytest

from app.agents import coordinator, helpers
from app.agents.helpers import HelperBox
from app.db import factory_today, now_iso
from tests.conftest import bearer


def fail(
    store, iid: str, *, line: str = "L1", op: str = "op-02", dtype: str = "skipped_stitches", day: str | None = None
):
    return store.set(
        "inspections",
        iid,
        {
            "style_id": "ST-1042",
            "line_id": line,
            "date": day or factory_today(),
            "created_at": now_iso(),
            "result": "fail",
            "defects": [{"type": dtype, "likely_operation_id": op, "severity": "major"}],
            "likely_operation_id": op,
        },
    )


def event(store, iid: str, engine: str = "direct") -> dict:
    return coordinator.handle_event(
        store, {"type": "inspection.completed", "inspection_id": iid}, by="t", engine=engine
    )


def bodies(store, ids) -> dict[str, str]:
    return {store.get("messages", m)["to_user_id"]: store.get("messages", m)["body"] for m in ids}


# --- inspector -> supervisor ----------------------------------------------------------------


def test_one_fail_is_watched_the_second_at_the_same_step_opens_a_ticket(store) -> None:
    fail(store, "i1")
    first = event(store, "i1")
    assert first["result"] == {"outcome": "watching", "fails_at_step": 1}
    assert first["message_ids"] == [] and store.query("tickets") == []

    fail(store, "i2")
    second = event(store, "i2")
    ticket_id = second["result"]["ticket_id"]
    ticket = store.get("tickets", ticket_id)
    assert ticket_id == f"tk-{factory_today()}-L1-op-02-1"
    assert (ticket["status"], ticket["operation"], ticket["machine"], ticket["defect_type"]) == (
        "open",
        "Collar attach",
        "single needle",
        "skipped_stitches",
    )
    assert ticket["inspection_ids"] == ["i1", "i2"]
    sent = bodies(store, second["message_ids"])
    assert set(sent) == {"u-maint", "u-sup-l1"}  # Line 1's supervisor only
    assert "check the machine at Collar attach (single needle machine) on Line 1" in sent["u-maint"]
    assert sent["u-sup-l1"].startswith("Line 1: 2 pieces failed today for skipped stitches at Collar attach.")
    assert second["routed_to"] == "inspector"


def test_more_fails_join_the_open_ticket_without_new_alerts(store) -> None:
    for i in (1, 2, 3):
        fail(store, f"i{i}")
    event(store, "i1"), event(store, "i2")
    third = event(store, "i3")
    assert third["result"]["outcome"] == "ticket" and third["message_ids"] == []
    assert store.get("tickets", third["result"]["ticket_id"])["inspection_ids"] == ["i1", "i2", "i3"]


def test_after_the_fix_a_new_repeat_opens_a_second_ticket(client, store) -> None:
    for i in (1, 2):
        fail(store, f"i{i}")
        event(store, f"i{i}")
    first = f"tk-{factory_today()}-L1-op-02-1"
    assert (
        client.post(f"/tickets/{first}/close", headers=bearer("maintenance"), json={"note": "new needle"}).status_code
        == 200
    )
    # The fails before the fix were handled: one new fail is only watched, two open a new ticket.
    fail(store, "i3")
    assert event(store, "i3")["result"] == {"outcome": "watching", "fails_at_step": 1}
    fail(store, "i4")
    again = event(store, "i4")
    assert again["result"]["ticket_id"] == f"tk-{factory_today()}-L1-op-02-2"
    assert store.get("tickets", again["result"]["ticket_id"])["inspection_ids"] == ["i3", "i4"]
    assert "2 pieces failed today" in bodies(store, again["message_ids"])["u-sup-l1"]


@pytest.mark.parametrize(
    "setup",
    [
        lambda s: fail(s, "i2", op="op-05"),  # another step
        lambda s: fail(s, "i2", line="L2"),  # another line
        lambda s: fail(s, "i2", day="2020-01-01"),  # another day
    ],
)
def test_fails_elsewhere_do_not_count(store, setup) -> None:
    fail(store, "i1")
    setup(store)
    assert event(store, "i1")["result"]["outcome"] == "watching"


def test_passes_and_unknown_steps_need_nothing(store) -> None:
    store.set("inspections", "ok", {"line_id": "L1", "date": factory_today(), "result": "pass"})
    store.set("inspections", "nostep", {"line_id": "L1", "date": factory_today(), "result": "fail"})
    for iid in ("ok", "nostep"):
        assert event(store, iid)["result"] == {"outcome": "nothing_to_do"}
    assert event(store, "missing")["result"] == {"outcome": "no_inspection"}
    # No-ops stay out of the audit log: most pieces pass.
    assert not [a for a in store.query("audit_log") if a["action"] == "coordinator.handled"]


def test_every_tool_call_is_audited_with_its_helper(store) -> None:
    fail(store, "i1"), fail(store, "i2")
    run = event(store, "i2")
    entries = [a for a in store.query("audit_log") if a["target"] == run["run_id"]]
    actors = {(a["actor"], a["action"]) for a in entries}
    assert {
        ("agent:inspector_helper", "tool.open_ticket"),
        ("agent:inspector_helper", "tool.send_alert"),
        ("agent:supervisor_helper", "tool.send_alert"),
        ("agent:coordinator", "coordinator.handled"),
    } == actors


def test_helpers_can_only_message_their_roles(store) -> None:
    box = HelperBox(store, helper="supervisor", run_id="r")
    assert box.send_alert("merchandiser", "hi")["status"] == "refused"
    assert box.open_ticket("L1", "op-02", "x", [], "2026-12-09")["status"] == "refused"
    assert box.save_buyer_update("ST-1042", "2026-12-09", "s", "b")["status"] == "refused"
    assert box.request_approval("hold_batch", "B-102", "hold")["status"] == "refused"


# --- supervisor: behind target --------------------------------------------------------------


def output(store, pieces, hours=4.0, line="L1") -> dict:
    return coordinator.handle_event(
        store, {"type": "line.output", "line_id": line, "pieces": pieces, "hours": hours}, engine="direct"
    )


def test_behind_target_names_the_slowest_step(store) -> None:
    run = output(store, 180)  # 45 an hour against the approved plan's 60
    assert run["result"]["outcome"] == "behind" and run["routed_to"] == "supervisor"
    assert bodies(store, run["message_ids"]) == {
        "u-sup-l1": "Line 1 is making about 45 pieces an hour against a target of 60. "
        "The slowest step in the plan is Placket set; check for a queue of pieces there first."
    }


def test_within_ten_percent_is_on_target(store) -> None:
    assert output(store, 216)["result"] == {"outcome": "on_target", "per_hour": 54.0, "target_per_hour": 60}


def test_no_approved_plan_no_alert(store) -> None:
    for p in store.query("line_plans"):
        store.set("line_plans", p["id"], {"status": "replaced"}, merge=True)
    assert output(store, 10)["result"]["outcome"] == "no_target"


# --- merchandiser ------------------------------------------------------------------------------


def test_buyer_update_is_a_draft_built_from_the_days_data(store) -> None:
    from app.db import factory_yesterday

    day = factory_yesterday()  # the seed's day: 72 checks, 4 fails, B-102 failed measurement
    run = coordinator.handle_event(store, {"type": "buyer_update", "style_id": "ST-1042", "day": day}, engine="direct")
    doc = store.get("buyer_updates", f"bu-ST-1042-{day}")
    assert run["routed_to"] == "merchandiser" and doc["status"] == "draft"
    assert doc["subject"] == f"Men's pique polo: production update for {day}"
    assert doc["body"].splitlines()[:5] == [
        "Dear Northwind Apparel team,",
        "",
        f"Update on Men's pique polo for {day}:",
        "- Inline quality: 72 pieces checked, defect rate 5.6%.",
        "- Final measurement: 2 of 3 batches within your size chart. 1 more still being measured. "
        "Batch B-102 is held for re-checking "
        "and will not ship until it passes.",
    ]
    assert doc["gmail_draft"] is False  # Gmail is not set up in tests
    assert store.query("messages") == []  # nothing is sent


def test_a_buyer_update_a_person_sent_is_not_overwritten(client, store) -> None:
    day = factory_today()
    coordinator.handle_event(store, {"type": "buyer_update", "style_id": "ST-1042", "day": day}, engine="direct")
    r = client.post(f"/buyer-updates/bu-ST-1042-{day}/sent", headers=bearer("merchandiser"))
    assert r.status_code == 200 and r.json()["status"] == "sent"
    assert client.post(f"/buyer-updates/bu-ST-1042-{day}/sent", headers=bearer("merchandiser")).status_code == 409
    again = coordinator.handle_event(
        store, {"type": "buyer_update", "style_id": "ST-1042", "day": day}, engine="direct"
    )
    assert again["result"]["status"] == "refused"


def test_gmail_draft_goes_to_the_drafts_folder(monkeypatch) -> None:
    seen = {}

    class FakeIMAP:
        def __init__(self, host, timeout):
            seen["host"] = host

        def __enter__(self):
            return self

        def __exit__(self, *a):
            pass

        def login(self, user, password):
            seen["login"] = (user, password)

        def append(self, mailbox, flags, when, data):
            seen.update(mailbox=mailbox, flags=flags, data=data)
            return "OK", [b""]

    monkeypatch.setattr(helpers.imaplib, "IMAP4_SSL", FakeIMAP)
    monkeypatch.setattr(
        helpers, "settings", dataclasses.replace(helpers.settings, smtp_user="me@gmail.com", smtp_password="abcd efgh")
    )
    assert helpers.save_gmail_draft("Polo update", "Dear team") is True
    assert seen["host"] == "imap.gmail.com" and seen["login"] == ("me@gmail.com", "abcdefgh")
    assert seen["mailbox"] == '"[Gmail]/Drafts"' and seen["flags"] == r"(\Draft)"
    assert b"Subject: Polo update" in seen["data"] and b"To:" not in seen["data"]


def test_no_gmail_draft_when_not_gmail_or_not_set_up(monkeypatch) -> None:
    assert helpers.save_gmail_draft("s", "b") is False
    monkeypatch.setattr(
        helpers,
        "settings",
        dataclasses.replace(helpers.settings, smtp_user="me@x.org", smtp_password="p", smtp_host="smtp.x.org"),
    )
    assert helpers.save_gmail_draft("s", "b") is False


# --- coordinator ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("ev", "reason"),
    [
        ({"type": "nope"}, "Unknown event type 'nope'"),
        ({"type": "inspection.completed"}, "needs inspection_id"),
        ({"type": "line.output", "line_id": "L1", "pieces": 5, "hours": 0}, "hours more than 0"),
    ],
)
def test_bad_events_are_refused(store, ev, reason) -> None:
    run = coordinator.handle_event(store, ev, engine="direct")
    assert run["status"] == "refused" and reason in run["reason"]


def test_adk_failure_falls_back_to_the_plain_helpers(store, monkeypatch) -> None:
    def broken(boxes, ev):
        raise RuntimeError("quota")

    monkeypatch.setattr(coordinator, "run_with_adk", broken)
    fail(store, "i1"), fail(store, "i2")
    run = event(store, "i2", engine="adk")
    assert run["status"] == "done" and "quota" in run["engine_error"]
    assert len(run["message_ids"]) == 2


def test_plain_helpers_fill_in_after_the_agent_without_doubling(store, monkeypatch) -> None:
    def agent_opens_ticket_only(boxes, ev):
        # The agent opened the ticket and told maintenance (its own words), then stopped.
        helpers.inspector_on_inspection(boxes["inspector"], ev["inspection_id"])

    monkeypatch.setattr(coordinator, "run_with_adk", agent_opens_ticket_only)
    fail(store, "i1"), fail(store, "i2")
    run = event(store, "i2", engine="adk")
    assert sorted(store.get("messages", m)["to_user_id"] for m in run["message_ids"]) == ["u-maint", "u-sup-l1"]
    assert len(store.query("tickets")) == 1


def test_agent_written_buyer_update_is_kept(store, monkeypatch) -> None:
    def agent_writes(boxes, ev):
        boxes["merchandiser"].save_buyer_update(ev["style_id"], ev["day"], "Polo update", "Dear team, all good.")

    monkeypatch.setattr(coordinator, "run_with_adk", agent_writes)
    day = factory_today()
    run = coordinator.handle_event(store, {"type": "buyer_update", "style_id": "ST-1042", "day": day}, engine="adk")
    assert run["result"]["by"] == "adk"
    assert store.get("buyer_updates", f"bu-ST-1042-{day}")["body"] == "Dear team, all good."


def test_a_helper_error_is_reported_not_raised(store, monkeypatch) -> None:
    def boom(box, iid):
        raise KeyError("x")

    monkeypatch.setattr(helpers, "inspector_on_inspection", boom)
    run = event(store, "i1")
    assert run["status"] == "failed"
    assert any(
        a["action"] == "coordinator.handled" and a["details"]["status"] == "failed" for a in store.query("audit_log")
    )


def test_adk_coordinator_has_three_helpers_with_fixed_tools(store) -> None:
    boxes = {n: HelperBox(store, helper=n, run_id="r") for n in helpers.HELPERS}
    agent = coordinator.build_coordinator(boxes, model="gemini-test")
    tools = {sub.name: sorted(t.__name__ for t in sub.tools) for sub in agent.sub_agents}
    assert tools == {
        "inspector_helper": ["check_inspection", "tell_supervisor"],
        "supervisor_helper": ["check_output"],
        "merchandiser_helper": ["buyer_update_facts", "save_buyer_update"],
    }
    assert agent.tools == [] and all(sub.disallow_transfer_to_peers for sub in agent.sub_agents)


def test_adk_tools_drive_the_same_helpers(store) -> None:
    boxes = {n: HelperBox(store, helper=n, run_id="r") for n in helpers.HELPERS}
    agent = coordinator.build_coordinator(boxes, model="gemini-test")
    tool = {t.__name__: t for sub in agent.sub_agents for t in sub.tools}
    fail(store, "i1"), fail(store, "i2")
    found = tool["check_inspection"]("i2")
    assert (found["handover"], found["line_id"], found["operation_id"]) == ("supervisor", "L1", "op-02")
    assert tool["tell_supervisor"]("tk-made-up")["status"] == "refused"  # only this event's ticket
    tool["tell_supervisor"](found["ticket_id"])
    assert boxes["supervisor"].messages_sent == 1
    facts = tool["buyer_update_facts"]("ST-1042", factory_today())
    assert facts["subject"].startswith("Men's pique polo")


# --- endpoints -----------------------------------------------------------------------------------


def test_demo_runs_the_whole_chain(client, store) -> None:
    r = client.post("/agents/demo", json={"engine": "direct"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ticket"]["operation"] == "Collar attach" and body["ticket"]["status"] == "open"
    assert sorted(m["to_user_id"] for m in body["messages"]) == ["u-maint", "u-sup-l1"]
    assert body["buyer_update"]["status"] == "draft"
    assert "24 pieces checked, defect rate 8.3%" in body["buyer_update"]["body"]
    assert "Collar attach: the machine is being checked" in body["buyer_update"]["body"]
    actions = {a["action"] for a in store.query("audit_log")}
    assert {
        "tool.open_ticket",
        "tool.send_alert",
        "tool.save_buyer_update",
        "coordinator.handled",
        "agents.demo",
    } <= actions
    # Again: same ticket, nobody told twice.
    again = client.post("/agents/demo", json={"engine": "direct"}).json()
    assert again["ticket"]["id"] == body["ticket"]["id"] and again["messages"] == []
    assert client.post("/agents/demo", headers=bearer("supervisor")).status_code == 403


def test_events_endpoint_checks_who_sends_what(client, store) -> None:
    out = {"type": "line.output", "line_id": "L1", "pieces": 180, "hours": 4, "engine": "direct"}
    assert client.post("/agents/events", json=out, headers=bearer("supervisor")).status_code == 403  # not their line
    store.set("lines", "L1", {"supervisor_id": "t-supervisor"}, merge=True)
    assert client.post("/agents/events", json=out, headers=bearer("supervisor")).status_code == 200
    assert client.post("/agents/events", json=out, headers=bearer("inspector")).status_code == 403
    assert client.post("/agents/events", json=out, headers=bearer("engineer")).status_code == 403
    bad = {"type": "line.output", "line_id": "L1", "engine": "direct"}
    r = client.post("/agents/events", json=bad, headers=bearer("supervisor"))
    assert r.status_code == 422 and "needs pieces, hours" in r.json()["detail"]["message"]


def test_tickets_list_and_close(client, store) -> None:
    client.post("/agents/demo", json={"engine": "direct"})
    tickets = client.get("/tickets", headers=bearer("maintenance")).json()
    assert len(tickets) == 1
    tid = tickets[0]["id"]
    assert client.post(f"/tickets/{tid}/close", headers=bearer("inspector")).status_code == 403
    assert client.post(f"/tickets/{tid}/close", headers=bearer("maintenance")).status_code == 200
    assert client.post(f"/tickets/{tid}/close", headers=bearer("maintenance")).status_code == 409
    assert client.post("/tickets/nope/close", headers=bearer("maintenance")).status_code == 404
    assert client.get("/tickets", headers=bearer("maintenance")).json() == []
    assert client.get("/tickets?status=closed", headers=bearer("maintenance")).json()[0]["closed_by"] == "t-maintenance"


def test_buyer_updates_are_for_merchandisers(client) -> None:
    client.post("/agents/demo", json={"engine": "direct"})
    assert client.get("/buyer-updates", headers=bearer("supervisor")).status_code == 403
    assert len(client.get("/buyer-updates", headers=bearer("merchandiser")).json()) == 1
    assert client.post("/buyer-updates/nope/sent", headers=bearer("merchandiser")).status_code == 404


def test_two_runs_racing_open_one_ticket_and_alert_once(store, monkeypatch) -> None:
    fail(store, "i1"), fail(store, "i2")
    real_create = store.create
    raced = []

    def other_run_wins(collection, doc_id, data):
        if collection == "tickets" and not raced:
            raced.append(doc_id)
            real_create(collection, doc_id, {**data, "run_id": "other-run"})  # the other run gets there first
        return real_create(collection, doc_id, data)

    monkeypatch.setattr(store, "create", other_run_wins)
    run = event(store, "i2")
    assert run["result"]["outcome"] == "ticket" and run["message_ids"] == []
    assert len(store.query("tickets")) == 1


def test_an_old_inspection_opens_a_ticket_for_its_own_day(store) -> None:
    fail(store, "i1", day="2026-01-05"), fail(store, "i2", day="2026-01-05")
    run = event(store, "i2")
    assert run["result"]["ticket_id"] == "tk-2026-01-05-L1-op-02-1"
    assert "2 pieces failed on 2026-01-05" in bodies(store, run["message_ids"])["u-sup-l1"]


def test_one_gmail_draft_per_buyer_update(store, monkeypatch) -> None:
    calls = []
    monkeypatch.setattr(helpers, "save_gmail_draft", lambda subject, body: calls.append(subject) or True)
    ev = {"type": "buyer_update", "style_id": "ST-1042", "day": factory_today()}
    coordinator.handle_event(store, ev, engine="direct")
    coordinator.handle_event(store, ev, engine="direct")
    assert len(calls) == 1 and store.get("buyer_updates", f"bu-ST-1042-{factory_today()}")["gmail_draft"] is True


def test_passing_pieces_never_start_the_agent(store, monkeypatch) -> None:
    started = []
    monkeypatch.setattr(coordinator, "run_with_adk", lambda boxes, ev: started.append(ev))
    store.set("inspections", "ok", {"line_id": "L1", "date": factory_today(), "result": "pass"})
    event(store, "ok", engine="adk")
    assert started == []
    fail(store, "i1")
    event(store, "i1", engine="adk")
    assert len(started) == 1


def test_an_agent_draft_for_another_style_does_not_count(store, monkeypatch) -> None:
    store.set("styles", "ST-2000", {"name": "Crew tee", "buyer": "Contoso"})

    def wrong_style(boxes, ev):
        boxes["merchandiser"].save_buyer_update("ST-1042", ev["day"], "Wrong", "Wrong style")

    monkeypatch.setattr(coordinator, "run_with_adk", wrong_style)
    day = factory_today()
    run = coordinator.handle_event(store, {"type": "buyer_update", "style_id": "ST-2000", "day": day}, engine="adk")
    assert run["result"]["buyer_update_id"] == f"bu-ST-2000-{day}" and "by" not in run["result"]
    assert store.get("buyer_updates", f"bu-ST-2000-{day}")["subject"].startswith("Crew tee")
