"""Alerts (#16): sending queued messages, the Chat and Gmail channels, and timed workflows."""

from __future__ import annotations

import dataclasses
import io
import smtplib
import urllib.error
from datetime import datetime, timedelta

import pytest

from app.alerts import channels as channels_module
from app.alerts import deliver as deliver_module
from app.alerts import schedule
from app.alerts.channels import AlertError, ChatChannel, EmailChannel
from app.alerts.deliver import Channels, chat_text, deliver_queued, email_subject
from app.db import FACTORY_TZ
from app.routers import workflows as workflows_router
from tests.conftest import bearer
from tests.test_runtime import DEFECTS, REPORT, _save

WEBHOOK = "https://chat.googleapis.com/v1/spaces/AAA/messages?key=k&token=t"


class FakeChat:
    def __init__(self, *errors: AlertError) -> None:
        self.sent: list[str] = []
        self.errors = list(errors)

    def send(self, text: str) -> None:
        if self.errors:
            raise self.errors.pop(0)
        self.sent.append(text)


class FakeEmail:
    def __init__(self, *errors: AlertError) -> None:
        self.sent: list[tuple[str, str, str]] = []
        self.errors = list(errors)

    def send(self, to: str, subject: str, body: str) -> None:
        if self.errors:
            raise self.errors.pop(0)
        self.sent.append((to, subject, body))


def queue(store, mid: str, *, channel: str = "chat", to: str = "u-sup-l1", body: str = "Line 1: defects 5%.", **kw):
    user = store.get("users", to) or {}
    return store.set(
        "messages",
        mid,
        {
            "to_user_id": to,
            "to_name": user.get("name"),
            "to_role": user.get("role"),
            "channel": channel,
            "body": body,
            "status": "queued",
            "created_at": f"2026-12-09T0{len(mid) % 10}:00:00+00:00",
            **kw,
        },
    )


# --- delivery ------------------------------------------------------------------------


def test_queued_messages_are_sent_and_audited(store) -> None:
    queue(store, "m1")
    queue(store, "m2", channel="email", to="u-merch", body="Batch B-102 failed final check.\nDetails follow.")
    chat, email = FakeChat(), FakeEmail()

    report = deliver_queued(store, Channels(chat=chat, email=email))

    assert report.as_dict()["sent"] == 2
    assert chat.sent == ["*LineSight* · for Kasun Silva (supervisor)\nLine 1: defects 5%."]
    assert email.sent == [
        (
            "u-merch@example.com",
            "LineSight: Batch B-102 failed final check.",
            "Batch B-102 failed final check.\nDetails follow.",
        )
    ]
    m1, m2 = store.get("messages", "m1"), store.get("messages", "m2")
    assert (m1["status"], m1["attempts"], m1["error"]) == ("sent", 1, None)
    assert m2["sent_to"] == "u-merch@example.com" and m2["sent_at"]
    assert sorted(a["target"] for a in store.query("audit_log") if a["action"] == "message.sent") == ["m1", "m2"]
    # Sent messages are not sent again.
    assert deliver_queued(store, Channels(chat=chat, email=email)).as_dict()["sent"] == 0


def test_alert_email_to_sends_every_email_to_one_inbox(store) -> None:
    queue(store, "m1", channel="email", to="u-merch")
    email = FakeEmail()
    deliver_queued(store, Channels(email=email, email_to="team@example.org"))
    assert email.sent[0][0] == "team@example.org"


def test_a_passing_error_is_retried_then_given_up(store) -> None:
    queue(store, "m1")
    busy = AlertError("Google Chat said 503 Service Unavailable", retry=True)
    chat = FakeChat(busy, busy, busy)

    for expected in ("queued", "queued", "failed"):
        deliver_queued(store, Channels(chat=chat))
        assert store.get("messages", "m1")["status"] == expected
    msg = store.get("messages", "m1")
    assert msg["attempts"] == deliver_module.MAX_ATTEMPTS and "503" in msg["error"]
    assert [a["target"] for a in store.query("audit_log") if a["action"] == "message.failed"] == ["m1"]


def test_a_retry_that_works_is_sent(store) -> None:
    queue(store, "m1")
    chat = FakeChat(AlertError("timeout", retry=True))
    assert deliver_queued(store, Channels(chat=chat)).as_dict()["retrying"] == 1
    assert deliver_queued(store, Channels(chat=chat)).as_dict()["sent"] == 1
    assert store.get("messages", "m1")["attempts"] == 2


def test_a_lasting_error_fails_at_once(store) -> None:
    queue(store, "m1")
    deliver_queued(store, Channels(chat=FakeChat(AlertError("Google Chat said 404 Not Found", retry=False))))
    assert store.get("messages", "m1")["status"] == "failed"


def test_a_person_without_an_email_address_fails(store) -> None:
    store.set("users", "u-new", {"name": "New Person", "role": "merchandiser"})
    queue(store, "m1", channel="email", to="u-new")
    deliver_queued(store, Channels(email=FakeEmail()))
    msg = store.get("messages", "m1")
    assert msg["status"] == "failed" and msg["error"] == "New Person has no email address"


def test_messages_wait_while_their_channel_is_off(store) -> None:
    queue(store, "m1")
    queue(store, "m2", channel="email", to="u-merch")
    report = deliver_queued(store, Channels(email=FakeEmail()))
    assert report.as_dict()["waiting_for_setup"] == 1 and report.as_dict()["sent"] == 1
    assert store.get("messages", "m1")["status"] == "queued"
    assert "attempts" not in store.get("messages", "m1")
    # Once Chat is set up it goes out.
    assert deliver_queued(store, Channels(chat=FakeChat())).as_dict()["sent"] == 1


def test_a_message_stuck_in_sending_is_picked_up_later(store) -> None:
    old = (datetime.now(FACTORY_TZ) - timedelta(minutes=30)).isoformat()
    new = datetime.now(FACTORY_TZ).isoformat()
    queue(store, "m-old", status="sending", claimed_at=old)
    queue(store, "m-new", status="sending", claimed_at=new)  # another run is sending it now
    chat = FakeChat()
    deliver_queued(store, Channels(chat=chat))
    assert len(chat.sent) == 1 and store.get("messages", "m-old")["status"] == "sent"
    assert store.get("messages", "m-new")["status"] == "sending"


def test_delivery_stops_at_the_limit_oldest_first(store) -> None:
    for i in range(5):
        queue(store, f"m{i}", created_at=f"2026-12-09T0{i}:00:00+00:00")
    deliver_queued(store, Channels(chat=FakeChat()), limit=2)
    assert [m["id"] for m in store.query("messages", where=[("status", "==", "sent")])] == ["m0", "m1"]


def test_text_formats() -> None:
    assert chat_text({"body": "Hi"}) == "*LineSight* · for team\nHi"
    assert email_subject({"body": ""}) == "LineSight: Alert"
    assert email_subject({"body": "x" * 80}) == "LineSight: " + "x" * 70 + "…"


def test_channels_from_settings() -> None:
    from app.config import settings

    off = Channels.from_settings(dataclasses.replace(settings, google_chat_webhook_url="", smtp_user=""))
    assert off.chat is None and off.email is None
    on = Channels.from_settings(
        dataclasses.replace(
            settings, google_chat_webhook_url=WEBHOOK, smtp_user="me@gmail.com", smtp_password="app", alert_email_to=""
        )
    )
    assert isinstance(on.chat, ChatChannel) and isinstance(on.email, EmailChannel)
    assert on.email.sender == "me@gmail.com" and on.email_to == ""


# --- channels -------------------------------------------------------------------------


def test_chat_webhook_must_be_google_chat() -> None:
    with pytest.raises(ValueError, match="must start with https://chat.googleapis.com/"):
        ChatChannel("https://example.com/hook")


def test_chat_posts_json_text(monkeypatch) -> None:
    seen = {}

    def fake_urlopen(request, timeout):
        seen.update(url=request.full_url, body=request.data, headers=dict(request.header_items()), timeout=timeout)
        return io.BytesIO(b"{}")

    monkeypatch.setattr(channels_module.urllib.request, "urlopen", fake_urlopen)
    ChatChannel(WEBHOOK).send("Hello ✓")
    assert seen["url"] == WEBHOOK and seen["body"] == b'{"text": "Hello \\u2713"}'
    assert seen["headers"]["Content-type"].startswith("application/json")


@pytest.mark.parametrize(("code", "retry"), [(400, False), (404, False), (429, True), (500, True), (503, True)])
def test_chat_errors_never_show_the_webhook(monkeypatch, code, retry) -> None:
    def fail(request, timeout):
        raise urllib.error.HTTPError(request.full_url, code, "Nope", {}, None)

    monkeypatch.setattr(channels_module.urllib.request, "urlopen", fail)
    with pytest.raises(AlertError) as exc:
        ChatChannel(WEBHOOK).send("x")
    assert exc.value.retry is retry and "token" not in str(exc.value) and str(code) in str(exc.value)


def test_chat_network_error_is_retried(monkeypatch) -> None:
    def fail(request, timeout):
        raise urllib.error.URLError("no route to host")

    monkeypatch.setattr(channels_module.urllib.request, "urlopen", fail)
    with pytest.raises(AlertError, match="no route to host") as exc:
        ChatChannel(WEBHOOK).send("x")
    assert exc.value.retry


class FakeSMTP:
    instances: list[FakeSMTP] = []
    fail_with: Exception | None = None

    def __init__(self, host, port, timeout, context=None) -> None:
        self.host, self.port, self.calls = host, port, []
        FakeSMTP.instances.append(self)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.calls.append("quit")

    def starttls(self, context):
        self.calls.append("starttls")

    def login(self, user, password):
        self.calls.append(("login", user))
        if FakeSMTP.fail_with:
            raise FakeSMTP.fail_with

    def send_message(self, msg):
        self.calls.append(("send", msg["From"], msg["To"], msg["Subject"], msg.get_content().strip()))


@pytest.fixture
def smtp(monkeypatch):
    FakeSMTP.instances, FakeSMTP.fail_with = [], None
    monkeypatch.setattr(channels_module.smtplib, "SMTP", FakeSMTP)
    monkeypatch.setattr(channels_module.smtplib, "SMTP_SSL", FakeSMTP)
    return FakeSMTP


def test_email_uses_starttls_then_logs_in(smtp) -> None:
    EmailChannel("smtp.gmail.com", 587, "me@gmail.com", "app-pass", "me@gmail.com").send("you@x.org", "Subj", "Body")
    assert smtp.instances[0].calls == [
        "starttls",
        ("login", "me@gmail.com"),
        ("send", "me@gmail.com", "you@x.org", "Subj", "Body"),
        "quit",
    ]


def test_email_on_port_465_uses_ssl(smtp) -> None:
    EmailChannel("smtp.gmail.com", 465, "me@gmail.com", "p", "me@gmail.com").send("you@x.org", "S", "B")
    assert "starttls" not in smtp.instances[0].calls


@pytest.mark.parametrize(
    ("error", "retry", "text"),
    [
        (smtplib.SMTPAuthenticationError(535, b"bad"), False, "refused the login"),
        (smtplib.SMTPRecipientsRefused({"you@x.org": (550, b"no")}), False, "refused the address you@x.org"),
        (smtplib.SMTPServerDisconnected("gone"), True, "Could not send the email"),
    ],
)
def test_email_errors(smtp, error, retry, text) -> None:
    smtp.fail_with = error
    with pytest.raises(AlertError, match=text) as exc:
        EmailChannel("h", 587, "u", "secret-pass", "u").send("you@x.org", "S", "B")
    assert exc.value.retry is retry and "secret-pass" not in str(exc.value)
    assert smtp.instances[0].calls[-1] == "quit"  # the connection is closed


# --- timed workflows ------------------------------------------------------------------


def at(day: str, hm: str) -> datetime:
    return datetime.fromisoformat(f"{day}T{hm}:00").replace(tzinfo=FACTORY_TZ)


def active_report(store, *, time: str = "08:00", days: list[str] | None = None, activated: str | None = None) -> str:
    wf = {**REPORT, "trigger": {"type": "schedule", "time": time, **({"days": days} if days else {})}}
    wid = _save(store, wf, "wf-report", status="active")
    store.set("workflows", wid, {"activated_at": activated or "2026-12-01T00:00:00+00:00"}, merge=True)
    return wid


def due_ids(store, now: datetime) -> list[tuple[str, str]]:
    return [(doc["id"], slot) for doc, slot in schedule.due_workflows(store, now)]


def test_a_scheduled_workflow_is_due_once_its_time_has_passed(store) -> None:
    active_report(store)
    assert due_ids(store, at("2026-12-09", "07:59")) == []
    assert due_ids(store, at("2026-12-09", "08:00")) == [("wf-report", "2026-12-09T08:00+05:30")]
    assert due_ids(store, at("2026-12-09", "21:00")) == [("wf-report", "2026-12-09T08:00+05:30")]  # made up later


def test_due_uses_factory_time_whatever_the_callers_zone(store) -> None:
    active_report(store)
    utc_0230 = datetime.fromisoformat("2026-12-09T02:30:00+00:00")  # 08:00 in Colombo
    assert due_ids(store, utc_0230) == [("wf-report", "2026-12-09T08:00+05:30")]


def test_not_due_on_other_days_paused_event_or_switched_on_late(store) -> None:
    active_report(store, days=["mon", "tue"])
    assert due_ids(store, at("2026-12-09", "09:00")) == []  # a Wednesday
    active_report(store, activated="2026-12-09T03:00:00+00:00")  # 08:30 in Colombo
    assert due_ids(store, at("2026-12-09", "09:00")) == []  # first run is tomorrow
    assert due_ids(store, at("2026-12-10", "08:00")) == [("wf-report", "2026-12-10T08:00+05:30")]
    store.set("workflows", "wf-report", {"status": "paused"}, merge=True)
    assert due_ids(store, at("2026-12-10", "09:00")) == []
    _save(store, DEFECTS, "wf-defects", status="active")  # event trigger: never scheduled
    assert due_ids(store, at("2026-12-10", "09:00")) == []


def test_run_due_runs_once_and_sends_the_report(store) -> None:
    active_report(store)
    store.set("workflows", "wf-broken", {"workflow": {"name": "old"}, "status": "active"})  # skipped, not fatal
    email = FakeEmail()
    now = at("2026-12-09", "08:01")

    result = schedule.run_due(store, now, Channels(email=email))

    assert [(r["workflow_id"], r["status"]) for r in result["runs"]] == [("wf-report", "done")]
    run = store.get("workflow_runs", result["runs"][0]["run_id"])
    assert run["date"] == "2026-12-08"  # yesterday's lines
    assert result["delivery"]["sent"] == 1
    to, subject, body = email.sent[0]
    assert to == "u-manager@example.com" and subject == "LineSight: LineSight report for 2026-12-08"
    assert store.get("workflows", "wf-report")["last_scheduled_slot"] == "2026-12-09T08:00+05:30"
    # Called again (every minute): nothing runs twice.
    again = schedule.run_due(store, at("2026-12-09", "08:02"), Channels(email=email))
    assert again["runs"] == [] and len(email.sent) == 1


def test_one_failing_workflow_does_not_stop_the_rest(store, monkeypatch) -> None:
    active_report(store)

    def boom(*args, **kwargs):
        raise RuntimeError("store down")

    monkeypatch.setattr(schedule.runtime, "run_workflow", boom)
    result = schedule.run_due(store, at("2026-12-09", "08:01"), Channels())
    assert result["runs"][0]["status"] == "failed"
    assert any(a["action"] == "workflow.failed" for a in store.query("audit_log"))
    # It is not retried every minute.
    assert schedule.run_due(store, at("2026-12-09", "08:02"), Channels())["runs"] == []


# --- endpoint ---------------------------------------------------------------------------


@pytest.fixture
def token(monkeypatch):
    monkeypatch.setattr(
        workflows_router, "settings", dataclasses.replace(workflows_router.settings, scheduler_token="s3cret")
    )
    monkeypatch.setattr(deliver_module, "settings", dataclasses.replace(deliver_module.settings, smtp_user=""))
    return "s3cret"


def test_run_due_endpoint_auth(client, anon, token) -> None:
    assert anon.post("/workflows/run-due").status_code == 401
    assert client.post("/workflows/run-due", headers=bearer("inspector")).status_code == 403
    assert anon.post("/workflows/run-due", headers={"X-Scheduler-Token": "wrong"}).status_code == 401
    r = anon.post("/workflows/run-due", headers={"X-Scheduler-Token": token})
    assert r.status_code == 200, r.text
    assert set(r.json()) == {"checked_at", "runs", "delivery"}
    assert client.post("/workflows/run-due").status_code == 200  # a manager can press it too


def test_scheduler_token_is_refused_when_not_set(anon, monkeypatch) -> None:
    monkeypatch.setattr(
        workflows_router, "settings", dataclasses.replace(workflows_router.settings, scheduler_token="")
    )
    assert anon.post("/workflows/run-due", headers={"X-Scheduler-Token": ""}).status_code == 401


def test_run_due_endpoint_runs_and_audits(client, store, token) -> None:
    yesterday = (datetime.now(FACTORY_TZ) - timedelta(days=1)).isoformat()
    active_report(store, time="00:00", activated=yesterday)
    body = client.post("/workflows/run-due", headers={"X-Scheduler-Token": token}).json()
    assert [r["workflow_id"] for r in body["runs"]] == ["wf-report"]
    assert body["delivery"]["waiting_for_setup"] == 1  # Gmail is not set up in tests
    entry = next(a for a in store.query("audit_log") if a["action"] == "workflow.run_due")
    assert entry["actor"] == "system:scheduler" and entry["details"]["runs"][0]["workflow_id"] == "wf-report"


def test_activating_records_when(client, store) -> None:
    wid = _save(store, REPORT, "wf-report")
    client.post(f"/workflows/{wid}/activate")
    doc = store.get("workflows", wid)
    assert doc["activated_at"] == doc["updated_at"]


def test_in_process_scheduler_checks_on_its_interval(monkeypatch) -> None:
    import time

    from fastapi.testclient import TestClient

    from app import main

    calls = []
    monkeypatch.setattr(main, "settings", dataclasses.replace(main.settings, scheduler_interval_s=0.01))
    monkeypatch.setattr(
        main, "run_due", lambda s: calls.append(s) or {"runs": [], "delivery": {"sent": 0, "failed": 0}}
    )
    with TestClient(main.app):
        deadline = time.monotonic() + 5
        while len(calls) < 2 and time.monotonic() < deadline:
            time.sleep(0.01)
    count = len(calls)
    time.sleep(0.05)
    assert count >= 2 and len(calls) == count  # keeps checking, and stops with the app
