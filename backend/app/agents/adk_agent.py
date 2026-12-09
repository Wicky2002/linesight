"""The Google ADK agent that carries out a fired workflow.

It gets only the guarded tools (read_line_data, make_report, send_alert, request_approval and
the cross-module ones the workflow uses: find_cause, rebalance_line, check_shipments,
schedule_time_studies),
each a thin wrapper over the guarded ToolBox, so it cannot do anything else: no other
tools, no other recipients, no big action without an approval. Its job is to turn the
plan into tool calls and write the messages in plain words for busy people.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

from app.agents.tools import ToolBox
from app.config import settings
from app.workflows.schema import Workflow

APP_NAME = "linesight"
INSTRUCTION = """You are LineSight's workflow agent in a garment factory.
A manager's workflow has fired. Carry out ITS ACTIONS ONCE EACH using your tools, then stop.

Rules:
- Only do the actions listed. Never add recipients, actions or follow-ups of your own.
- send_alert: write 1-2 short, plain sentences with the key number and what to check.
  Never name, blame or rank individual workers.
- For a report, call make_report first, then send its text with send_alert.
- hold_batch, send_email and move_workers are big actions: call request_approval with a
  one-sentence summary. Never claim the action is done; it waits for a manager.
- find_cause, rebalance_line, check_shipments and schedule_time_studies do their own
  messaging or approval request: call each one once with the ids given, nothing more.
- If a tool answers "refused", do not retry it. When finished, reply with one short line."""


def build_agent(box: ToolBox):
    """The ADK agent bound to one run's ToolBox. Exactly four tools."""
    from google.adk.agents import LlmAgent
    from google.adk.models import Gemini

    from app import gemini

    def read_line_data(day: str, line_id: str = "") -> dict:
        """Read one day's numbers for every line, or one line: defect rate, inspections, batches failed.

        Args:
            day: factory day as YYYY-MM-DD.
            line_id: e.g. "L1"; leave empty for all lines.
        """
        return box.read_line_data(day, line_id or None)

    def make_report(day: str) -> dict:
        """Build the plain-text daily report for all lines on a day (YYYY-MM-DD)."""
        return box.make_report(day)

    def send_alert(to_role: str, message: str, line_id: str = "", channel: str = "chat") -> dict:
        """Send a short message to everyone with a role (for a supervisor, the supervisor of line_id).

        Args:
            to_role: manager, supervisor, inspector, engineer, merchandiser or maintenance.
            message: 1-2 plain sentences.
            line_id: the line it is about, e.g. "L1"; empty if it is about the whole factory.
            channel: "chat" or "email".
        """
        return box.send_alert(to_role, message, line_id or None, channel)

    def request_approval(kind: str, target: str, summary: str) -> dict:
        """Ask a manager to approve a big action. Nothing happens until they approve.

        Args:
            kind: hold_batch, send_email or move_workers.
            target: what it applies to, e.g. a batch id like "B-102".
            summary: one sentence a manager can decide on.
        """
        return box.request_approval(kind, target, summary)

    def find_cause(day: str, line_id: str = "", to_role: str = "supervisor", operation_id: str = "") -> dict:
        """Find why a step makes defects (time study pace, line plan load, open tickets) and send it to a role.

        Args:
            day: factory day as YYYY-MM-DD.
            line_id: e.g. "L1"; empty for every line with failed pieces.
            to_role: who gets the explanation, usually supervisor or engineer.
            operation_id: the step, e.g. "op-02"; empty for the step with most failed pieces.
        """
        return box.find_cause(line_id or None, day, to_role, operation_id or None)

    def rebalance_line(line_id: str, reason: str) -> dict:
        """Draft a new line plan for a line that is behind, with measured SMVs, and ask a manager to approve it.

        Args:
            line_id: e.g. "L1".
            reason: one sentence, e.g. "output 41 pieces/hour, 68% of target, for 2 hours".
        """
        return box.rebalance_line(line_id, reason)

    def check_shipments(day: str, to_role: str = "merchandiser") -> dict:
        """Forecast every open order and alert a role about orders that will be late or are tight.

        Args:
            day: factory day as YYYY-MM-DD.
            to_role: usually merchandiser.
        """
        return box.check_shipments(day, to_role)

    def schedule_time_studies(style_id: str, line_id: str, day: str, within_days: int = 2) -> dict:
        """Create time study tasks for a line's new style and tell the engineer.

        Args:
            style_id: e.g. "ST-2001".
            line_id: e.g. "L2".
            day: factory day as YYYY-MM-DD.
            within_days: working days to finish them in.
        """
        return box.schedule_time_studies(style_id, line_id, day, within_days)

    tools = [read_line_data, make_report, send_alert, request_approval]
    extra = {
        "find_cause": find_cause,
        "rebalance_line": rebalance_line,
        "check_shipments": check_shipments,
        "schedule_time_studies": schedule_time_studies,
    }
    tools += [fn for name, fn in extra.items() if any(a.tool == name for a in box.workflow.actions)]
    return LlmAgent(
        name="workflow_runner",
        model=Gemini(model=settings.gemini_model, client=gemini.new_client()),
        instruction=INSTRUCTION,
        tools=tools,
    )


def _task(wf: Workflow, fired: list[dict[str, Any]], day: str) -> str:
    items = [
        {
            "line_id": f.get("line_id"),
            "why": f.get("reason"),
            "batch_id": (f.get("context") or {}).get("batch_id"),
            "likely_step": (f.get("context") or {}).get("operation_id"),
            "style_id": (f.get("context") or {}).get("style_id"),
        }
        for f in fired
    ]
    actions = [a.model_dump(exclude_none=True) for a in wf.actions]
    return (
        f"Workflow: {wf.name}. {wf.description}\n"
        f"Data day: {day}\n"
        f"It fired for: {json.dumps(items)}\n"
        f"Actions to carry out for each: {json.dumps(actions)}\n"
        "send_report = make_report then send_alert; create_ticket = send_alert to maintenance; "
        "hold_batch and send_email = request_approval."
    )


async def _run(box: ToolBox, wf: Workflow, fired: list[dict[str, Any]], day: str) -> str:
    from google.adk.runners import InMemoryRunner
    from google.genai import types

    runner = InMemoryRunner(agent=build_agent(box), app_name=APP_NAME)
    session = await runner.session_service.create_session(app_name=APP_NAME, user_id="system")
    message = types.Content(role="user", parts=[types.Part(text=_task(wf, fired, day))])
    final = ""
    async for event in runner.run_async(user_id="system", session_id=session.id, new_message=message):
        if event.content and event.content.parts:
            text = "".join(p.text or "" for p in event.content.parts if getattr(p, "text", None))
            if text:
                final = text
    await runner.close()
    return final


def run_with_adk(box: ToolBox, wf: Workflow, fired: list[dict[str, Any]], day: str) -> str:
    """Run the agent to completion in its own event loop. Returns its final text; raises on model errors.

    Call from a worker thread (sync routes and background tasks are), never from inside a running loop.
    """
    return asyncio.run(_run(box, wf, fired, day))
