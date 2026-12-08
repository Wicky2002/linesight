"""The only four things the workflow agent can do, with the safety rules built in.

- read_line_data    read-only numbers for a day (and line)
- make_report       plain-text summary of a day's lines
- send_alert        queue a message to people by ROLE (only roles the workflow names)
- request_approval  create a pending approval for a big action (hold a batch, email the
                    buyer, move workers). The action itself only happens when a manager approves.

Guards live here, not in the prompt, so they hold whether the ADK agent or the plain
executor calls them: max messages per run, allowed roles and approval kinds, and
idempotent writes (the same alert or approval in one run is written once). Every call is
written to the audit log. Messages go to the `messages` collection with status "queued";
the alerts module (#16) delivers them by Google Chat or Gmail.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from app import audit
from app.db import Store, now_iso
from app.workflows.dry_run import line_stats
from app.workflows.schema import Workflow

ACTOR = "agent:workflow_runner"
# Big actions: never done by the agent, only requested. move_workers is for line-plan workflows.
APPROVAL_KINDS = {"hold_batch", "send_email", "move_workers"}


class ToolBox:
    def __init__(
        self,
        store: Store,
        *,
        workflow_id: str,
        workflow: Workflow,
        run_id: str,
        max_messages: int,
        by: str | None = None,
    ) -> None:
        self.store = store
        self.workflow_id = workflow_id
        self.run_id = run_id
        self.max_messages = max_messages
        self.by = by
        self.messages_sent = 0
        self.message_ids: list[str] = []
        self.approval_ids: list[str] = []
        self.calls: list[dict[str, Any]] = []
        self.stopped: str | None = None
        self.alert_roles = {a.to_role for a in workflow.actions if a.tool in ("send_alert", "send_report")}
        if any(a.tool == "create_ticket" for a in workflow.actions):
            self.alert_roles.add("maintenance")
        self.approval_kinds = {a.tool for a in workflow.actions if a.tool in APPROVAL_KINDS}

    # --- helpers -----------------------------------------------------------------------
    def _key(self, *parts: Any) -> str:
        raw = json.dumps([self.run_id, *parts], sort_keys=True, default=str)
        return hashlib.sha1(raw.encode()).hexdigest()[:16]

    def _log(self, tool: str, args: dict[str, Any], result: dict[str, Any]) -> dict[str, Any]:
        self.calls.append({"tool": tool, "args": args, "status": result.get("status")})
        audit.record(
            self.store,
            actor=ACTOR,
            action=f"tool.{tool}",
            target=self.run_id,
            details={"workflow_id": self.workflow_id, "args": args, "result": result},
            by=self.by,
        )
        return result

    def _recipients(self, role: str, line_id: str | None) -> list[dict[str, Any]]:
        if role == "supervisor" and line_id:
            line = self.store.get("lines", line_id) or {}
            sup = self.store.get("users", line["supervisor_id"]) if line.get("supervisor_id") else None
            if sup:
                return [sup]
        users = self.store.query("users", where=[("role", "==", role)])
        if role == "supervisor" and line_id:
            users = [u for u in users if u.get("line_id") in (line_id, None)]
        return users

    # --- the four tools ----------------------------------------------------------------
    def read_line_data(self, day: str, line_id: str | None = None) -> dict[str, Any]:
        inspections = self.store.query("inspections", where=[("date", "==", day)])
        batches = self.store.query("batches", where=[("date", "==", day)])
        lines = sorted({d["line_id"] for d in inspections + batches})
        if line_id:
            lines = [line_id]
        data = {
            lid: line_stats(
                [i for i in inspections if i["line_id"] == lid], [b for b in batches if b["line_id"] == lid]
            )
            for lid in lines
        }
        return self._log("read_line_data", {"day": day, "line_id": line_id}, {"status": "ok", "lines": data})

    def make_report(self, day: str) -> dict[str, Any]:
        inspections = self.store.query("inspections", where=[("date", "==", day)])
        batches = self.store.query("batches", where=[("date", "==", day)])
        names = {ln["id"]: ln["name"] for ln in self.store.query("lines")}
        rows = []
        for lid in sorted({d["line_id"] for d in inspections + batches}):
            s = line_stats([i for i in inspections if i["line_id"] == lid], [b for b in batches if b["line_id"] == lid])
            failed = ", ".join(s["batches_failed"]) or "none"
            top = f", most common defect {s['top_defect'].replace('_', ' ')}" if s["top_defect"] else ""
            rows.append(
                f"{names.get(lid, lid)}: defect rate {s['defect_rate']}% over {s['inspections']} checks{top}; "
                f"{s['batches']} batches measured, failed: {failed}."
            )
        text = f"LineSight report for {day}\n" + ("\n".join(rows) if rows else "No production data for this day.")
        return self._log("make_report", {"day": day}, {"status": "ok", "text": text})

    def send_alert(self, to_role: str, message: str, line_id: str | None = None, channel: str = "chat") -> dict:
        args = {"to_role": to_role, "line_id": line_id, "channel": channel, "message": message[:500]}
        if self.stopped:
            return self._log("send_alert", args, {"status": "refused", "reason": self.stopped})
        if to_role not in self.alert_roles:
            reason = f"this workflow may only message: {', '.join(sorted(r for r in self.alert_roles if r))}"
            return self._log("send_alert", args, {"status": "refused", "reason": reason})
        if channel not in ("chat", "email"):
            channel = "chat"
        message = message.strip()[:500]
        if not message:
            return self._log("send_alert", args, {"status": "refused", "reason": "empty message"})

        sent, skipped = [], []
        for user in self._recipients(to_role, line_id):
            # One message per person per line per run, however often the agent asks.
            doc_id = "msg_" + self._key("alert", user["id"], line_id)
            if self.store.get("messages", doc_id):
                skipped.append(user["id"])
                continue
            if self.messages_sent >= self.max_messages:
                self.stopped = f"message limit reached ({self.max_messages} per run)"
                audit.record(
                    self.store,
                    actor=ACTOR,
                    action="workflow.limit_reached",
                    target=self.run_id,
                    details={"workflow_id": self.workflow_id, "limit": "messages_per_run", "max": self.max_messages},
                    by=self.by,
                )
                break
            self.store.set(
                "messages",
                doc_id,
                {
                    "run_id": self.run_id,
                    "workflow_id": self.workflow_id,
                    "to_user_id": user["id"],
                    "to_name": user.get("name"),
                    "to_role": to_role,
                    "line_id": line_id,
                    "channel": channel,
                    "body": message,
                    "status": "queued",
                    "created_at": now_iso(),
                },
            )
            self.messages_sent += 1
            self.message_ids.append(doc_id)
            sent.append(user.get("name") or user["id"])

        status = "queued" if sent else ("already_sent" if skipped else "refused")
        result: dict[str, Any] = {"status": status, "to": sent}
        if self.stopped:
            result["reason"] = self.stopped
        elif not sent and not skipped:
            result["reason"] = f"nobody has the role '{to_role}'"
        return self._log("send_alert", args, result)

    def request_approval(self, kind: str, target: str, summary: str, details: dict | None = None) -> dict:
        args = {"kind": kind, "target": target, "summary": summary[:300]}
        if kind not in APPROVAL_KINDS:
            return self._log("request_approval", args, {"status": "refused", "reason": f"unknown kind '{kind}'"})
        if kind not in self.approval_kinds:
            reason = f"this workflow cannot ask for '{kind}'"
            return self._log("request_approval", args, {"status": "refused", "reason": reason})
        if kind == "hold_batch" and not self.store.get("batches", target):
            return self._log("request_approval", args, {"status": "refused", "reason": f"no batch '{target}'"})

        doc_id = "ap_" + self._key("approval", kind, target)
        existing = self.store.get("approvals", doc_id)
        if existing and details and not existing.get("details"):
            # The agent asked first (its summary wins); the plan adds who/what for when it is approved.
            self.store.set("approvals", doc_id, {"details": details}, merge=True)
        if not existing:
            self.store.set(
                "approvals",
                doc_id,
                {
                    "kind": kind,
                    "target": target,
                    "summary": summary.strip()[:300],
                    "details": details or {},
                    "requested_by": ACTOR,
                    "workflow_id": self.workflow_id,
                    "workflow_run_id": self.run_id,
                    "status": "pending",
                    "decided_by": None,
                    "decided_at": None,
                    "created_at": now_iso(),
                },
            )
        if doc_id not in self.approval_ids:
            self.approval_ids.append(doc_id)
        return self._log("request_approval", args, {"status": "pending", "approval_id": doc_id})
