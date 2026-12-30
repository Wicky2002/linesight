"""Workflow builder: the 3 design-doc examples, rejection rules and dry runs on the seed."""

import pytest
from pydantic import ValidationError

from app import gemini
from app.workflows.schema import Workflow
from tests.conftest import bearer

# What Gemini should return for the three design-doc requests.
EXAMPLES = {
    "Every morning at 8, send me a report of yesterday's lines": {
        "workflow": {
            "name": "Daily line report",
            "description": "Sends yesterday's line results to the manager at 8 am.",
            "trigger": {"type": "schedule", "time": "08:00"},
            "conditions": [],
            "actions": [{"tool": "send_report", "to_role": "manager", "channel": "email"}],
            "needs_approval": False,
        },
        "unsupported": [],
    },
    "If defects go above 3%, alert the supervisor": {
        "workflow": {
            "name": "Defect rate alert",
            "description": "Alerts the line supervisor when the defect rate passes 3%.",
            "trigger": {"type": "event", "event": "inspection.completed"},
            "conditions": [{"metric": "defect_rate", "op": ">", "value": 3}],
            "actions": [{"tool": "send_alert", "to_role": "supervisor", "channel": "chat"}],
            "needs_approval": False,
        },
        "unsupported": [],
    },
    "If a batch fails final check, hold it and email the buyer": {
        "workflow": {
            "name": "Hold failed batches",
            "description": "Holds a failed batch and emails the merchandiser for the buyer.",
            "trigger": {"type": "event", "event": "batch.measured"},
            "conditions": [{"metric": "batch_status", "op": "==", "status": "fail"}],
            "actions": [
                {"tool": "hold_batch"},
                {"tool": "send_email", "to_role": "merchandiser", "message": "Batch failed final measurement."},
            ],
            "needs_approval": False,  # the server must force this to True
        },
        "unsupported": [],
    },
}


@pytest.fixture
def fake_gemini(monkeypatch):
    calls = []

    def fake(contents, schema, system=None):
        calls.append({"contents": contents, "system": system})
        return EXAMPLES[contents[0]] if contents[0] in EXAMPLES else fake.reply

    fake.reply = None
    monkeypatch.setattr(gemini, "generate_json", fake)
    return fake


def _draft_and_test(client, request: str) -> tuple[dict, dict]:
    r = client.post("/workflows/draft", json={"request": request})
    assert r.status_code == 200, r.text
    draft = r.json()
    t = client.post(f"/workflows/{draft['id']}/test", json={})
    assert t.status_code == 200, t.text
    return draft, t.json()


def test_daily_report_fires_once_with_both_lines(client, fake_gemini) -> None:
    draft, run = _draft_and_test(client, "Every morning at 8, send me a report of yesterday's lines")
    assert draft["status"] == "draft"
    assert "every day at 08:00" in draft["summary"]
    assert len(run["fired"]) == 1
    preview = run["fired"][0]["actions"][0]["preview"]
    assert "L1: defect rate 8.3%" in preview and "L2: defect rate 2.8%" in preview


def test_defect_alert_fires_for_line_1_only(client, fake_gemini) -> None:
    draft, run = _draft_and_test(client, "If defects go above 3%, alert the supervisor")
    assert draft["workflow"]["needs_approval"] is False
    assert [f["line_id"] for f in run["fired"]] == ["L1"]
    fired = run["fired"][0]
    assert fired["trigger_id"] == "in-seed-L1-10"
    assert "Kasun Silva" in fired["actions"][0]["to"]
    assert run["events_checked"] == 72


def test_failed_batch_is_held_with_approval(client, fake_gemini) -> None:
    draft, run = _draft_and_test(client, "If a batch fails final check, hold it and email the buyer")
    assert draft["workflow"]["needs_approval"] is True
    assert "approves" in draft["summary"]
    assert [f["trigger_id"] for f in run["fired"]] == ["B-102"]
    tools = [(a["tool"], a["needs_approval"]) for a in run["fired"][0]["actions"]]
    assert tools == [("hold_batch", True), ("send_email", True)]


def test_dry_run_is_saved_and_audited(client, fake_gemini, store) -> None:
    draft, run = _draft_and_test(client, "If defects go above 3%, alert the supervisor")
    assert store.get("workflow_runs", run["run_id"])["mode"] == "dry_run"
    actions = {a["action"] for a in store.query("audit_log")}
    assert {"workflow.drafted", "workflow.tested"} <= actions


def test_unsupported_request_is_rejected(client, fake_gemini, store) -> None:
    fake_gemini.reply = {
        "workflow": EXAMPLES["If defects go above 3%, alert the supervisor"]["workflow"],
        "unsupported": ["rank the slowest operators"],
    }
    r = client.post("/workflows/draft", json={"request": "Alert on defects and rank the slowest operators"})
    assert r.status_code == 422
    assert r.json()["detail"]["unsupported"] == ["rank the slowest operators"]
    assert [w for w in store.query("workflows") if w.get("source") != "seed"] == []


def test_unknown_tool_is_rejected(client, fake_gemini) -> None:
    bad = {**EXAMPLES["If defects go above 3%, alert the supervisor"]["workflow"]}
    bad["actions"] = [{"tool": "order_thread"}]
    fake_gemini.reply = {"workflow": bad, "unsupported": []}
    r = client.post("/workflows/draft", json={"request": "Order more thread when defects rise"})
    assert r.status_code == 422
    assert "not valid" in r.json()["detail"]["message"]


def test_invalid_draft_gets_one_retry_told_what_was_wrong(client, fake_gemini, monkeypatch) -> None:
    good = EXAMPLES["If defects go above 3%, alert the supervisor"]["workflow"]
    bad = {**good, "conditions": [{"metric": "defect_rate", "op": ">", "value": 3, "hours": 999999}]}
    replies = [{"workflow": bad, "unsupported": []}, {"workflow": good, "unsupported": []}]
    asked = []

    def fake(contents, schema, system=None):
        asked.append(contents[0])
        return replies[len(asked) - 1]

    monkeypatch.setattr(gemini, "generate_json", fake)
    request = "පැයක් ඇතුළත දෝෂ 3% ට වඩා වැඩි වුණොත් සුපර්වයිසර්ට කියන්න"
    r = client.post("/workflows/draft", json={"request": request})
    assert r.status_code == 200, r.text
    assert r.json()["request"] == request  # what the manager typed, not the retry note
    assert len(asked) == 2
    assert asked[1].startswith(request) and "hours" in asked[1]


@pytest.mark.parametrize(
    ("body", "written_in"),
    [({}, "plain English"), ({"language": "si"}, "in Sinhala script"), ({"language": "ta"}, "in Tamil script")],
)
def test_draft_name_and_description_follow_the_language_on_screen(client, monkeypatch, body, written_in) -> None:
    asked = []

    def fake(contents, schema, system=None):
        asked.append(system)
        return {"unsupported": ["x"]}

    monkeypatch.setattr(gemini, "generate_json", fake)
    r = client.post("/workflows/draft", json={"request": "alert the supervisor", **body}, headers=bearer("manager"))
    assert r.status_code == 422
    assert written_in in asked[0].split("Write `name`")[1]


def test_draft_refuses_a_language_the_app_does_not_have(client) -> None:
    body = {"request": "alert the supervisor", "language": "fr"}
    assert client.post("/workflows/draft", json=body, headers=bearer("manager")).status_code == 422


def test_without_gemini_key_draft_returns_503(client) -> None:
    r = client.post("/workflows/draft", json={"request": "If defects go above 3%, alert the supervisor"})
    assert r.status_code == 503


def test_dry_run_on_empty_day_says_so(client, fake_gemini) -> None:
    draft = client.post("/workflows/draft", json={"request": "If defects go above 3%, alert the supervisor"}).json()
    run = client.post(f"/workflows/{draft['id']}/test", json={"date": "2020-01-01"}).json()
    assert run["fired"] == [] and "seed" in run["summary"]


@pytest.mark.parametrize(
    "workflow",
    [
        {"trigger": {"type": "schedule", "time": "8am"}},
        {"trigger": {"type": "event"}},
        {"conditions": [{"metric": "batch_status", "op": "==", "status": "fail"}]},  # wrong event
        {"conditions": [{"metric": "defect_rate", "op": ">", "value": 300}]},
        {"actions": []},
        {"actions": [{"tool": "send_alert"}]},  # no recipient
    ],
)
def test_schema_rejects_bad_workflows(workflow) -> None:
    base = EXAMPLES["If defects go above 3%, alert the supervisor"]["workflow"]
    with pytest.raises(ValidationError):
        Workflow.model_validate({**base, **workflow})
