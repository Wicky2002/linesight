"""Send queued messages (issue #16).

The workflow agent's send_alert tool and approved send_email requests write `messages`
documents with status "queued". deliver_queued() sends them:

    queued -> sending -> sent
                      -> queued again, after a wait (a passing error; MAX_ATTEMPTS tries in all)
                      -> failed (a lasting error for this message, or out of tries)

A message is claimed ("sending") with an atomic update before it is sent, so two runs at
the same time never send it twice; one stuck in "sending" (the process died) is picked up
again after STALE_AFTER.

A channel that is not set up, or whose setup is wrong (bad Gmail password, deleted Chat
webhook), is off: its messages stay queued and go out once it is fixed.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

from app import audit
from app.alerts.channels import AlertError, ChatChannel, EmailChannel
from app.config import Settings, settings
from app.db import Doc, Store

log = logging.getLogger(__name__)

ACTOR = "system:alerts"
MAX_ATTEMPTS = 3
BATCH_SIZE = 50
STALE_AFTER = timedelta(minutes=10)
FIRST_RETRY_AFTER = timedelta(minutes=2)  # then 4 minutes: three tries span about 6 minutes


class Chat(Protocol):
    def send(self, text: str) -> None: ...


class Email(Protocol):
    def send(self, to: str, subject: str, body: str) -> None: ...


@dataclass
class Channels:
    chat: Chat | None = None
    email: Email | None = None
    email_to: str = ""  # every email goes here when set
    setup_errors: dict[str, str] = field(default_factory=dict)  # channel -> what is wrong

    @classmethod
    def from_settings(cls, s: Settings = settings) -> Channels:
        channels = cls(email_to=s.alert_email_to)
        if s.google_chat_webhook_url:
            try:
                channels.chat = ChatChannel(s.google_chat_webhook_url)
            except ValueError as exc:  # a typo must not stop email alerts too
                channels.setup_errors["chat"] = str(exc)
                log.warning("Google Chat alerts are off: %s", exc)
        if s.smtp_user and s.smtp_password:
            # Gmail shows app passwords in groups of four; other servers' passwords may hold spaces.
            password = s.smtp_password.replace(" ", "") if s.smtp_host == "smtp.gmail.com" else s.smtp_password
            channels.email = EmailChannel(s.smtp_host, s.smtp_port, s.smtp_user, password, sender=s.smtp_user)
        return channels


@dataclass
class DeliveryReport:
    sent: list[str] = field(default_factory=list)
    retrying: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)
    waiting: list[str] = field(default_factory=list)  # channel off or broken
    channel_errors: dict[str, str] = field(default_factory=dict)

    @property
    def anything_happened(self) -> bool:
        return bool(self.sent or self.retrying or self.failed or self.channel_errors)

    def as_dict(self) -> dict[str, Any]:
        return {
            "sent": len(self.sent),
            "retrying": len(self.retrying),
            "failed": len(self.failed),
            "waiting_for_setup": len(self.waiting),
            "channel_errors": self.channel_errors,
            "message_ids": {"sent": self.sent, "retrying": self.retrying, "failed": self.failed},
        }


def chat_text(msg: Doc) -> str:
    who = msg.get("to_name") or msg.get("to_user_id") or "team"
    role = msg.get("to_role")
    return f"*LineSight* · for {who}{f' ({role})' if role else ''}\n{msg.get('body', '')}"


def email_subject(msg: Doc, *, shared_inbox: bool = False) -> str:
    body = (msg.get("body") or "").strip()
    first = body.splitlines()[0] if body else "Alert"
    # In a shared demo inbox, say who each copy is for.
    who = f" for {msg.get('to_name') or msg.get('to_user_id')}" if shared_inbox and msg.get("to_user_id") else ""
    return f"LineSight{who}: {first[:70]}{'…' if len(first) > 70 else ''}"


def _email_address(store: Store, msg: Doc, channels: Channels) -> str | None:
    if channels.email_to:
        return channels.email_to
    user = store.get("users", msg["to_user_id"]) if msg.get("to_user_id") else None
    return (user or {}).get("email")


def _at(raw: str | None) -> datetime:
    try:
        return datetime.fromisoformat(raw) if raw else datetime.min.replace(tzinfo=UTC)
    except ValueError:
        return datetime.min.replace(tzinfo=UTC)


def _pending(store: Store, now: datetime) -> list[Doc]:
    queued = [
        m for m in store.query("messages", where=[("status", "==", "queued")]) if _at(m.get("retry_after")) <= now
    ]
    stuck = [
        m
        for m in store.query("messages", where=[("status", "==", "sending")])
        if _at(m.get("claimed_at")) < now - STALE_AFTER
    ]
    return sorted(queued + stuck, key=lambda m: m.get("created_at", ""))


def _send(store: Store, msg: Doc, channels: Channels) -> str | None:
    """Send one message; returns the email address it went to (None for Chat)."""
    if msg.get("channel") == "email":
        to = _email_address(store, msg, channels)
        if not to:
            raise AlertError(f"{msg.get('to_name') or msg.get('to_user_id')} has no email address", retry=False)
        channels.email.send(to, email_subject(msg, shared_inbox=bool(channels.email_to)), msg.get("body", ""))
        return to
    channels.chat.send(chat_text(msg))
    return None


def deliver_queued(store: Store, channels: Channels | None = None, *, limit: int = BATCH_SIZE) -> DeliveryReport:
    """Send up to `limit` queued messages, oldest first. One bad message never stops the rest."""
    channels = channels or Channels.from_settings()
    report = DeliveryReport(channel_errors=dict(channels.setup_errors))
    now = datetime.now(UTC)
    off = {name for name in ("chat", "email") if getattr(channels, name) is None}

    for msg in _pending(store, now):
        if len(report.sent) + len(report.retrying) + len(report.failed) >= limit:
            break
        channel = "email" if msg.get("channel") == "email" else "chat"
        if channel in off:
            report.waiting.append(msg["id"])
            continue

        attempts = int(msg.get("attempts") or 0) + 1
        claimed = store.update_if(
            "messages",
            msg["id"],
            {"status": msg["status"], "claimed_at": msg.get("claimed_at")},
            {"status": "sending", "claimed_at": now.isoformat(timespec="seconds")},
        )
        if not claimed:
            continue  # another run took it

        try:
            to = _send(store, msg, channels)
        except AlertError as exc:
            if exc.channel_broken:
                # Every message on this channel would fail the same way: keep them for after the fix.
                off.add(channel)
                report.channel_errors[channel] = str(exc)
                store.set("messages", msg["id"], {"status": "queued", "error": str(exc)[:300]}, merge=True)
                report.waiting.append(msg["id"])
                log.warning("%s alerts are off until fixed: %s", channel, exc)
                continue
            _failed_try(store, msg, attempts, str(exc), final=not exc.retry or attempts >= MAX_ATTEMPTS, report=report)
            continue
        except Exception as exc:  # a bug or a store error: try again later, never stop the batch
            log.exception("sending message %s", msg["id"])
            _failed_try(store, msg, attempts, f"Unexpected error: {exc}", final=attempts >= MAX_ATTEMPTS, report=report)
            continue

        store.set(
            "messages",
            msg["id"],
            {
                "status": "sent",
                "attempts": attempts,
                "sent_at": now.isoformat(timespec="seconds"),
                "sent_to": to,
                "error": None,
            },
            merge=True,
        )
        report.sent.append(msg["id"])
        audit.record(
            store,
            actor=ACTOR,
            action="message.sent",
            target=msg["id"],
            details={"channel": channel, "to_user_id": msg.get("to_user_id"), "workflow_id": msg.get("workflow_id")},
        )
    return report


def _failed_try(store: Store, msg: Doc, attempts: int, error: str, *, final: bool, report: DeliveryReport) -> None:
    changes: Doc = {"status": "failed" if final else "queued", "attempts": attempts, "error": error[:300]}
    if not final:
        wait = FIRST_RETRY_AFTER * 2 ** (attempts - 1)
        changes["retry_after"] = (datetime.now(UTC) + wait).isoformat(timespec="seconds")
    try:
        store.set("messages", msg["id"], changes, merge=True)
    except Exception:  # the store is down: the stale "sending" claim brings it back later
        log.exception("could not record the failed try of message %s", msg["id"])
        return
    (report.failed if final else report.retrying).append(msg["id"])
    log.warning("message %s %s: %s", msg["id"], "failed" if final else "will be retried", error)
    if final:
        audit.record(
            store,
            actor=ACTOR,
            action="message.failed",
            target=msg["id"],
            details={"channel": msg.get("channel"), "to_user_id": msg.get("to_user_id"), "error": error[:300]},
        )
