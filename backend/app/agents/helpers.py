"""Role helpers (issue #15): what the inspector, supervisor and merchandiser helpers do.

Each helper works through a HelperBox: the workflow runtime's guarded ToolBox (#14), plus two
writes of its own, so the same rules hold whether the ADK coordinator or plain code calls
them: only the roles a helper may message, at most N messages, every call in the audit log.

- Inspector helper: a piece failed at a step that already failed today on the same line
  -> opens a maintenance ticket, tells maintenance, and hands over to the supervisor helper.
- Supervisor helper: tells the line's supervisor which step is faulty (repeat defect) or
  which step is the slowest (behind target). It names steps, never people.
- Merchandiser helper: drafts the day's buyer update for the merchandiser to check and send.
  It is never sent by LineSight: it is saved as a draft (and put in Gmail's Drafts folder
  when Gmail is set up).

Plain code decides everything here; the ADK coordinator (app/agents/coordinator.py) only
routes the event and may word the messages. Its tool calls go through these same methods.
"""

from __future__ import annotations

import hashlib
import imaplib
import json
import logging
import time
from collections import Counter
from email.message import EmailMessage
from typing import Any

from app import audit
from app.agents.tools import ToolBox
from app.config import settings
from app.db import Doc, Store, factory_today, now_iso
from app.workflows.dry_run import line_stats

log = logging.getLogger(__name__)

REPEAT_FAILS = 2  # failed pieces at one step on one line in a day before a ticket opens
BEHIND_BY = 0.10  # below the plan's target by more than this -> the supervisor is told
MAX_MESSAGES = 5

HELPERS: dict[str, dict[str, Any]] = {
    "inspector": {"actor": "agent:inspector_helper", "alert_roles": {"maintenance", "supervisor"}},
    "supervisor": {"actor": "agent:supervisor_helper", "alert_roles": {"supervisor"}},
    "merchandiser": {"actor": "agent:merchandiser_helper", "alert_roles": set()},
}


class HelperBox(ToolBox):
    """ToolBox for one helper and one event: its own allowed roles, no approval kinds."""

    def __init__(self, store: Store, *, helper: str, run_id: str, by: str | None = None) -> None:
        spec = HELPERS[helper]
        self.store = store
        self.helper = helper
        self.actor = spec["actor"]
        self.workflow_id = f"helper:{helper}"
        self.run_id = run_id
        self.max_messages = MAX_MESSAGES
        self.by = by
        self.messages_sent = 0
        self.message_ids: list[str] = []
        self.approval_ids: list[str] = []
        self.calls: list[dict[str, Any]] = []
        self.stopped: str | None = None
        self.alert_roles = set(spec["alert_roles"])
        self.approval_kinds: set[str] = set()
        # Fields ToolBox gained for de-duplicating workflow re-runs. A helper handles one event per
        # run, so its messages stay unique per run (see _key below) and these stay empty.
        self.day = factory_today()
        self.refs: dict[str | None, list[str]] = {}
        self.already_done = 0

    def _key(self, *parts: Any) -> str:
        """One message per person per event run: keyed on the run, as before the workflow fix."""
        raw = json.dumps([self.run_id, *parts], sort_keys=True, default=str)
        return hashlib.sha1(raw.encode()).hexdigest()[:16]

    def _log(self, tool: str, args: dict[str, Any], result: dict[str, Any]) -> dict[str, Any]:
        self.calls.append({"tool": tool, "args": args, "status": result.get("status")})
        audit.record(
            self.store,
            actor=self.actor,
            action=f"tool.{tool}",
            target=self.run_id,
            details={"helper": self.helper, "args": args, "result": result},
            by=self.by,
        )
        return result

    # --- the helpers' own writes ----------------------------------------------------------
    def open_ticket(
        self, line_id: str, operation_id: str, defect_type: str, inspection_ids: list[str], day: str
    ) -> dict:
        """Open (or add to) the maintenance ticket for a step on a line on `day`. Never two open at once."""
        args = {"line_id": line_id, "operation_id": operation_id, "defect_type": defect_type, "day": day}
        if self.helper != "inspector":
            return self._log("open_ticket", args, {"status": "refused", "reason": "only the inspector helper"})
        for _ in range(3):  # a race lost to another run is settled on the next look
            current = open_ticket_for(self.store, line_id, operation_id, day)
            if current:
                ids = sorted({*current.get("inspection_ids", []), *inspection_ids})
                self.store.set("tickets", current["id"], {"inspection_ids": ids, "updated_at": now_iso()}, merge=True)
                # Opened earlier in this same event (by the ADK agent): still this event's ticket.
                status = "opened" if current.get("run_id") == self.run_id else "already_open"
                return self._log("open_ticket", args, {"status": status, "ticket_id": current["id"]})
            n = len(tickets_for(self.store, line_id, operation_id, day)) + 1
            op = self.store.get("operations", operation_id) or {}
            created = self.store.create(
                "tickets",
                f"tk-{day}-{line_id}-{operation_id}-{n}",
                {
                    "line_id": line_id,
                    "operation_id": operation_id,
                    "operation": op.get("name", operation_id),
                    "machine": op.get("machine"),
                    "defect_type": defect_type,
                    "inspection_ids": sorted(inspection_ids),
                    "date": day,
                    "status": "open",
                    "opened_by": self.actor,
                    "run_id": self.run_id,
                    "created_at": now_iso(),
                },
            )
            if created:  # only the run that created it alerts anyone
                return self._log("open_ticket", args, {"status": "opened", "ticket_id": created["id"]})
        return self._log("open_ticket", args, {"status": "refused", "reason": "could not open the ticket"})

    def save_buyer_update(self, style_id: str, day: str, subject: str, body: str) -> dict:
        """Save the buyer update as a draft for the merchandiser. It is never sent from here."""
        args = {"style_id": style_id, "day": day, "subject": subject[:120]}
        if self.helper != "merchandiser":
            return self._log("save_buyer_update", args, {"status": "refused", "reason": "only the merchandiser helper"})
        style = self.store.get("styles", style_id)
        if not style:
            return self._log("save_buyer_update", args, {"status": "refused", "reason": f"no style '{style_id}'"})
        doc_id = f"bu-{style_id}-{day}"
        text = {"subject": subject.strip()[:120], "body": body.strip()[:3000], "drafted_by": self.actor}
        saved = self.store.create(
            "buyer_updates",
            doc_id,
            {
                "style_id": style_id,
                "buyer": style.get("buyer"),
                "merchandiser_id": style.get("merchandiser_id"),
                "date": day,
                **text,
                "status": "draft",
                "gmail_draft": False,
                "created_at": now_iso(),
                "updated_at": now_iso(),
            },
        ) or self.store.update_if("buyer_updates", doc_id, {"status": "draft"}, {**text, "updated_at": now_iso()})
        if not saved:  # the merchandiser already sent it: leave what they sent alone
            return self._log("save_buyer_update", args, {"status": "refused", "reason": "already sent by a person"})
        gmail = bool(saved.get("gmail_draft"))
        if not gmail and save_gmail_draft(text["subject"], text["body"]):  # one Gmail draft per update
            gmail = True
            self.store.set("buyer_updates", doc_id, {"gmail_draft": True}, merge=True)
        return self._log(
            "save_buyer_update", args, {"status": "draft", "buyer_update_id": doc_id, "gmail_draft": gmail}
        )


def tickets_for(store: Store, line_id: str, operation_id: str, day: str) -> list[Doc]:
    same = store.query("tickets", where=[("line_id", "==", line_id), ("operation_id", "==", operation_id)])
    return [t for t in same if t.get("date") == day]


def open_ticket_for(store: Store, line_id: str, operation_id: str, day: str) -> Doc | None:
    return next((t for t in tickets_for(store, line_id, operation_id, day) if t.get("status") == "open"), None)


def save_gmail_draft(subject: str, body: str) -> bool:
    """Put a draft in the Gmail account's Drafts folder (IMAP, same app password). Never sends."""
    if not (settings.smtp_user and settings.smtp_password and settings.smtp_host == "smtp.gmail.com"):
        return False
    msg = EmailMessage()
    msg["From"], msg["Subject"] = settings.smtp_user, subject.replace("\n", " ")[:120]
    msg.set_content(body)
    try:
        with imaplib.IMAP4_SSL("imap.gmail.com", timeout=15) as imap:
            imap.login(settings.smtp_user, settings.smtp_password.replace(" ", ""))
            status, _ = imap.append(
                '"[Gmail]/Drafts"', r"(\Draft)", imaplib.Time2Internaldate(time.time()), msg.as_bytes()
            )
        return status == "OK"
    except (imaplib.IMAP4.error, OSError) as exc:
        log.warning("could not save the Gmail draft: %s", exc)
        return False


# --- helper logic ---------------------------------------------------------------------------


def _line_name(store: Store, line_id: str) -> str:
    return (store.get("lines", line_id) or {}).get("name", line_id)


def _op_name(store: Store, operation_id: str | None) -> str:
    return (store.get("operations", operation_id or "") or {}).get("name", operation_id or "an unknown step")


def _defect_type(inspection: Doc) -> str:
    op = inspection.get("likely_operation_id")
    types = [d.get("type") for d in inspection.get("defects", []) if d.get("likely_operation_id") in (op, None)]
    return next((t for t in types if t), "other")


def inspector_on_inspection(box: HelperBox, inspection_id: str) -> dict[str, Any]:
    """A piece was checked. Repeat defect at one step -> ticket, maintenance told, supervisor handover."""
    store = box.store
    ins = store.get("inspections", inspection_id)
    if not ins:
        return {"outcome": "no_inspection"}
    op_id, line_id = ins.get("likely_operation_id"), ins["line_id"]
    if ins.get("result") != "fail" or not op_id:
        return {"outcome": "nothing_to_do"}
    day = ins["date"]
    # Fails already handled by a ticket that maintenance closed don't count again.
    handled = {
        i for t in tickets_for(store, line_id, op_id, day) if t.get("status") == "closed" for i in t["inspection_ids"]
    }
    same_step = [
        i
        for i in store.query("inspections", where=[("line_id", "==", line_id), ("date", "==", day)])
        if i.get("result") == "fail" and i.get("likely_operation_id") == op_id and i["id"] not in handled
    ]
    if len(same_step) < REPEAT_FAILS:
        return {"outcome": "watching", "fails_at_step": len(same_step)}

    defect = Counter(_defect_type(i) for i in same_step).most_common(1)[0][0]
    ticket = box.open_ticket(line_id, op_id, defect, [i["id"] for i in same_step], day)
    result = {"outcome": "ticket", "ticket_id": ticket.get("ticket_id"), "fails_at_step": len(same_step)}
    if ticket["status"] != "opened":
        return result  # already open: maintenance and the supervisor know
    op, line = store.get("operations", op_id) or {}, _line_name(store, line_id)
    machine = f" ({op['machine']} machine)" if op.get("machine") else ""
    box.send_alert(
        "maintenance",
        f"Ticket {ticket['ticket_id']}: please check the machine at {_op_name(store, op_id)}{machine} on {line}. "
        f"{len(same_step)} pieces failed there {_when(day)} for {defect.replace('_', ' ')}.",
        line_id,
        "chat",
    )
    result["handover"] = "supervisor"
    return result


def _when(day: str) -> str:
    return "today" if day == factory_today() else f"on {day}"


def supervisor_repeat_defect(box: HelperBox, ticket_id: str, run_id: str) -> dict:
    """Tell the line's supervisor about a ticket opened in this event. Everything comes from the ticket."""
    ticket = box.store.get("tickets", ticket_id)
    if not ticket or ticket.get("run_id") != run_id or ticket.get("status") != "open":
        return box._log(
            "send_alert", {"ticket_id": ticket_id}, {"status": "refused", "reason": "not this event's ticket"}
        )
    line, step = _line_name(box.store, ticket["line_id"]), _op_name(box.store, ticket["operation_id"])
    text = (
        f"{line}: {len(ticket['inspection_ids'])} pieces failed {_when(ticket['date'])} "
        f"for {ticket['defect_type'].replace('_', ' ')} at {step}. "
        f"Maintenance ticket {ticket_id} is open; please check that step before the next batch."
    )
    return box.send_alert("supervisor", text, ticket["line_id"], "chat")


def _approved_plan(store: Store, line_id: str) -> Doc | None:
    plans = store.query("line_plans", where=[("line_id", "==", line_id), ("status", "==", "approved")])
    return max(plans, key=lambda p: p.get("decided_at") or p.get("created_at", ""), default=None)


def supervisor_output(box: HelperBox, line_id: str, pieces: int, hours: float) -> dict[str, Any]:
    """Pieces made so far today against the approved plan's target. Behind -> name the slowest step."""
    plan = _approved_plan(box.store, line_id)
    target = (plan or {}).get("target_per_hour")
    if not target:
        return {"outcome": "no_target", "reason": f"{line_id} has no approved line plan with a target"}
    rate = pieces / hours
    result: dict[str, Any] = {"outcome": "on_target", "per_hour": round(rate, 1), "target_per_hour": target}
    if rate >= target * (1 - BEHIND_BY):
        return result
    slow = _op_name(box.store, plan.get("bottleneck_operation_id"))
    text = (
        f"{_line_name(box.store, line_id)} is making about {rate:.0f} pieces an hour against a target of {target}. "
        f"The slowest step in the plan is {slow}; check for a queue of pieces there first."
    )
    result.update(outcome="behind", alert=box.send_alert("supervisor", text, line_id, "chat"))
    return result


def buyer_update_text(store: Store, style_id: str, day: str) -> tuple[str, str]:
    """Plain update for the buyer: quality, measurements, what is being fixed. No worker names."""
    style = store.get("styles", style_id) or {}
    inspections = [i for i in store.query("inspections", where=[("date", "==", day)]) if i.get("style_id") == style_id]
    batches = [b for b in store.query("batches", where=[("date", "==", day)]) if b.get("style_id") == style_id]
    style_lines = {ln["id"] for ln in store.query("lines") if ln.get("current_style_id") == style_id}
    tickets = [t for t in store.query("tickets", where=[("date", "==", day)]) if t.get("line_id") in style_lines]
    stats = line_stats(inspections, batches)

    lines = [f"Dear {style.get('buyer') or 'buyer'} team,", "", f"Update on {style.get('name', style_id)} for {day}:"]
    if stats["inspections"]:
        lines.append(f"- Inline quality: {stats['inspections']} pieces checked, defect rate {stats['defect_rate']}%.")
    judged = [b for b in batches if b.get("status") in ("pass", "fail")]
    if judged:
        held = [b["id"] for b in judged if b.get("status") == "fail"]
        passed = len(judged) - len(held)
        text = f"- Final measurement: {passed} of {len(judged)} batches within your size chart."
        if len(judged) < len(batches):
            text += f" {len(batches) - len(judged)} more still being measured."
        if held:
            text += f" Batch {', '.join(held)} is held for re-checking and will not ship until it passes."
        lines.append(text)
    for t in tickets:
        lines.append(
            f"- {t.get('defect_type', 'defect').replace('_', ' ').capitalize()} at {t.get('operation')}: "
            f"the machine is being checked ({'fixed' if t.get('status') == 'closed' else 'in progress'})."
        )
    if len(lines) == 3:
        lines.append("- No production data was recorded for this day.")
    lines += ["", "We will keep you posted.", "", "Best regards"]
    return f"{style.get('name', style_id)}: production update for {day}", "\n".join(lines)


def merchandiser_buyer_update(box: HelperBox, style_id: str, day: str) -> dict:
    subject, body = buyer_update_text(box.store, style_id, day)
    return box.save_buyer_update(style_id, day, subject, body)
