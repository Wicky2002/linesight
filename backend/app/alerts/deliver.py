"""Send queued messages (issue #16).

The workflow agent's send_alert tool and approved send_email requests write `messages`
documents with status "queued". deliver_queued() sends them:

    queued -> sending -> sent
                      -> queued again (a passing error, up to MAX_ATTEMPTS tries)
                      -> failed (a lasting error, or out of tries)

A channel with no settings is off: its messages stay queued, so they go out once it is set
up. Every message is claimed ("sending") before it is sent, so a run that overlaps another
skips it; one stuck in "sending" (the process died) is picked up again after STALE_AFTER.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

from app import audit
from app.alerts.channels import AlertError, ChatChannel, EmailChannel
from app.config import Settings, settings
from app.db import Doc, Store, now_iso

log = logging.getLogger(__name__)

ACTOR = "system:alerts"
MAX_ATTEMPTS = 3
BATCH_SIZE = 50
STALE_AFTER = timedelta(minutes=10)


class Chat(Protocol):
    def send(self, text: str) -> None: ...


class Email(Protocol):
    def send(self, to: str, subject: str, body: str) -> None: ...


@dataclass
class Channels:
    chat: Chat | None = None
    email: Email | None = None
    email_to: str = ""  # every email goes here when set

    @classmethod
    def from_settings(cls, s: Settings = settings) -> Channels:
        chat = ChatChannel(s.google_chat_webhook_url) if s.google_chat_webhook_url else None
        email = None
        if s.smtp_user and s.smtp_password:
            email = EmailChannel(s.smtp_host, s.smtp_port, s.smtp_user, s.smtp_password, sender=s.smtp_user)
        return cls(chat=chat, email=email, email_to=s.alert_email_to)


@dataclass
class DeliveryReport:
    sent: list[str] = field(default_factory=list)
    retrying: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)
    channel_off: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "sent": len(self.sent),
            "retrying": len(self.retrying),
            "failed": len(self.failed),
            "waiting_for_setup": len(self.channel_off),
            "message_ids": {"sent": self.sent, "retrying": self.retrying, "failed": self.failed},
        }


def chat_text(msg: Doc) -> str:
    who = msg.get("to_name") or msg.get("to_user_id") or "team"
    role = msg.get("to_role")
    return f"*LineSight* · for {who}{f' ({role})' if role else ''}\n{msg.get('body', '')}"


def email_subject(msg: Doc) -> str:
    first = (msg.get("body") or "").strip().splitlines()[0] if (msg.get("body") or "").strip() else "Alert"
    return f"LineSight: {first[:70]}{'…' if len(first) > 70 else ''}"


def _email_address(store: Store, msg: Doc, channels: Channels) -> str | None:
    if channels.email_to:
        return channels.email_to
    user = store.get("users", msg["to_user_id"]) if msg.get("to_user_id") else None
    return (user or {}).get("email")


def _pending(store: Store, now: datetime) -> list[Doc]:
    queued = store.query("messages", where=[("status", "==", "queued")])
    stuck = [
        m
        for m in store.query("messages", where=[("status", "==", "sending")])
        if datetime.fromisoformat(m.get("claimed_at") or "1970-01-01T00:00:00+00:00") < now - STALE_AFTER
    ]
    return sorted(queued + stuck, key=lambda m: m.get("created_at", ""))


def deliver_queued(store: Store, channels: Channels | None = None, *, limit: int = BATCH_SIZE) -> DeliveryReport:
    """Send up to `limit` queued messages, oldest first. Never raises for one bad message."""
    channels = channels or Channels.from_settings()
    report = DeliveryReport()
    for msg in _pending(store, datetime.now(UTC)):
        if len(report.sent) + len(report.retrying) + len(report.failed) >= limit:
            break
        channel = msg.get("channel") or "chat"
        if (channel == "chat" and not channels.chat) or (channel == "email" and not channels.email):
            report.channel_off.append(msg["id"])
            continue

        attempts = int(msg.get("attempts") or 0) + 1
        store.set("messages", msg["id"], {"status": "sending", "claimed_at": now_iso()}, merge=True)
        to = None
        try:
            if channel == "email":
                to = _email_address(store, msg, channels)
                if not to:
                    raise AlertError(f"{msg.get('to_name') or msg.get('to_user_id')} has no email address", retry=False)
                channels.email.send(to, email_subject(msg), msg.get("body", ""))
            else:
                channels.chat.send(chat_text(msg))
        except AlertError as exc:
            final = not exc.retry or attempts >= MAX_ATTEMPTS
            store.set(
                "messages",
                msg["id"],
                {"status": "failed" if final else "queued", "attempts": attempts, "error": str(exc)[:300]},
                merge=True,
            )
            (report.failed if final else report.retrying).append(msg["id"])
            log.warning("message %s %s: %s", msg["id"], "failed" if final else "will retry", exc)
            if final:
                audit.record(
                    store,
                    actor=ACTOR,
                    action="message.failed",
                    target=msg["id"],
                    details={"channel": channel, "to_user_id": msg.get("to_user_id"), "error": str(exc)[:300]},
                )
            continue

        store.set(
            "messages",
            msg["id"],
            {"status": "sent", "attempts": attempts, "sent_at": now_iso(), "sent_to": to, "error": None},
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
