"""The coordinator (issue #15): routes an event to the role helper that owns it.

    inspection.completed  -> inspector helper -> (repeat defect) supervisor helper
    line.output           -> supervisor helper (behind target?)
    buyer_update          -> merchandiser helper

Engine "adk": a Google ADK coordinator agent with three helper sub-agents. It transfers the
event to the right helper, which calls that helper's tools (the guarded HelperBox methods)
and words the messages. Then the plain helpers run anyway and fill in whatever the agent
skipped: their writes are idempotent (one alert per person per run, one open ticket per step,
one buyer-update draft per style and day), so nothing happens twice. If the agent fails,
the plain helpers do everything. Engine "direct": the plain helpers only.

handle_event() never raises: a helper problem must not break the request that caused it.
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

from app import audit
from app.agents import helpers
from app.agents.helpers import HelperBox
from app.config import settings
from app.db import Store, factory_today, new_id

log = logging.getLogger(__name__)
ACTOR = "agent:coordinator"
APP_NAME = "linesight"

ROUTES = {"inspection.completed": "inspector", "line.output": "supervisor", "buyer_update": "merchandiser"}

COORDINATOR_INSTRUCTION = """You are LineSight's coordinator in a garment factory.
You get one event as JSON. Transfer it to the ONE helper that owns it, then stop:
- inspection.completed -> inspector_helper
- line.output -> supervisor_helper
- buyer_update -> merchandiser_helper
Never answer the event yourself."""

RULES = """Rules: use only your tools, once each, with the ids given. Never name, blame or rank
individual workers: talk about steps, machines and lines. Messages are 1-2 short, plain
sentences with the key number and what to check. If a tool answers "refused", do not retry.
When done, reply with one short line."""

INSPECTOR_INSTRUCTION = f"""You are the quality inspector's helper.
Call check_inspection with the inspection_id. If it says a ticket was opened and hands over to
the supervisor, call tell_supervisor with its ticket_id.
{RULES}"""

SUPERVISOR_INSTRUCTION = f"""You are the line supervisor's helper.
For line.output, call check_output with line_id, pieces and hours. It alerts the supervisor
itself when the line is behind; do not send anything else.
{RULES}"""

MERCHANDISER_INSTRUCTION = f"""You are the merchandiser's helper.
Call buyer_update_facts with style_id and day, then save_buyer_update with a short, polite
email to the buyer built ONLY from those facts (no new numbers, promises or dates). It is
saved as a draft for the merchandiser; it is never sent automatically.
{RULES}"""


class EventError(ValueError):
    pass


def _check(event: dict[str, Any]) -> str:
    kind = event.get("type")
    if kind not in ROUTES:
        raise EventError(f"Unknown event type {kind!r}; expected one of {', '.join(ROUTES)}")
    need = {
        "inspection.completed": ("inspection_id",),
        "line.output": ("line_id", "pieces", "hours"),
        "buyer_update": ("style_id",),
    }[kind]
    missing = [k for k in need if event.get(k) in (None, "")]
    if missing:
        raise EventError(f"{kind} needs {', '.join(missing)}")
    if kind == "line.output" and (event["pieces"] < 0 or event["hours"] <= 0):
        raise EventError("pieces must be 0 or more and hours more than 0")
    return ROUTES[kind]


def _worth_an_agent(store: Store, event: dict[str, Any]) -> bool:
    """Most pieces pass: don't spend a Gemini call on an inspection that needs nothing."""
    if event["type"] != "inspection.completed":
        return True
    ins = store.get("inspections", event["inspection_id"]) or {}
    return ins.get("result") == "fail" and bool(ins.get("likely_operation_id"))


def run_direct(boxes: dict[str, HelperBox], event: dict[str, Any]) -> dict[str, Any]:
    """The plain helpers. Safe to run after the ADK agent (idempotent)."""
    kind = event["type"]
    if kind == "inspection.completed":
        result = helpers.inspector_on_inspection(boxes["inspector"], event["inspection_id"])
        if result.get("handover") == "supervisor":
            result["supervisor"] = helpers.supervisor_repeat_defect(
                boxes["supervisor"], result["ticket_id"], boxes["inspector"].run_id
            )
        return result
    if kind == "line.output":
        return helpers.supervisor_output(
            boxes["supervisor"], event["line_id"], int(event["pieces"]), float(event["hours"])
        )
    day = event["day"]
    for call in boxes["merchandiser"].calls:  # the ADK helper already wrote this draft
        if (
            call["tool"] == "save_buyer_update"
            and call["status"] == "draft"
            and (call["args"]["style_id"], call["args"]["day"]) == (event["style_id"], day)
        ):
            return {"status": "draft", "buyer_update_id": f"bu-{event['style_id']}-{day}", "by": "adk"}
    return helpers.merchandiser_buyer_update(boxes["merchandiser"], event["style_id"], day)


def handle_event(store: Store, event: dict[str, Any], by: str | None = None, engine: str | None = None) -> dict:
    """Route one event through the helpers. Returns what happened; never raises."""
    run_id = new_id("co")
    try:
        helper = _check(event)
    except EventError as exc:
        return {"run_id": run_id, "status": "refused", "reason": str(exc)}
    engine = (engine or settings.agent_engine).lower()
    boxes = {name: HelperBox(store, helper=name, run_id=run_id, by=by) for name in helpers.HELPERS}
    if event["type"] == "buyer_update":
        event = {**event, "day": event.get("day") or factory_today()}  # one day for the agent and the helper

    error = None
    if engine == "adk" and _worth_an_agent(store, event):
        try:
            run_with_adk(boxes, event)
        except Exception as exc:  # LLM down, quota, bad tool call: the plain helpers cover it
            error = f"ADK coordinator failed, used the plain helpers: {exc}"[:300]
            log.warning(error)
    try:
        result = run_direct(boxes, event)
        status = "done"
    except Exception as exc:
        log.exception("helper %s failed on %s", helper, event)
        result, status = {"error": str(exc)[:300]}, "failed"

    calls = [{"helper": name, **c} for name, box in boxes.items() for c in box.calls]
    summary = {
        "run_id": run_id,
        "status": status,
        "event": event,
        "routed_to": helper,
        "engine": engine,
        "engine_error": error,
        "result": result,
        "message_ids": [m for box in boxes.values() for m in box.message_ids],
        "tool_calls": calls,
    }
    if calls or status != "done":  # most inspections pass: don't log the no-ops
        audit.record(
            store,
            actor=ACTOR,
            action="coordinator.handled",
            target=run_id,
            details={"event": event, "routed_to": helper, "status": status, "engine": engine},
            model=settings.gemini_model if engine == "adk" and not error else None,
            by=by,
        )
    return summary


# --- ADK ----------------------------------------------------------------------------------


def build_coordinator(boxes: dict[str, HelperBox], model: Any):
    """The ADK coordinator with its three helper sub-agents, bound to one event's boxes."""
    from google.adk.agents import LlmAgent

    inspector, supervisor, merchandiser = boxes["inspector"], boxes["supervisor"], boxes["merchandiser"]

    def check_inspection(inspection_id: str) -> dict:
        """Look at a checked piece. Opens a maintenance ticket and tells maintenance if the same step failed again.

        Args:
            inspection_id: the inspection's id.
        """
        result = helpers.inspector_on_inspection(inspector, inspection_id)
        if result.get("handover") == "supervisor":
            ticket = inspector.store.get("tickets", result["ticket_id"]) or {}
            result.update(
                line_id=ticket.get("line_id"),
                operation_id=ticket.get("operation_id"),
                defect=ticket.get("defect_type"),
            )
        return result

    def tell_supervisor(ticket_id: str) -> dict:
        """Tell the line's supervisor which step keeps failing. Only for the ticket check_inspection just opened.

        Args:
            ticket_id: the ticket_id check_inspection returned.
        """
        return helpers.supervisor_repeat_defect(supervisor, ticket_id, inspector.run_id)

    def check_output(line_id: str, pieces: int, hours: float) -> dict:
        """Compare pieces made so far with the approved plan's target; alerts the supervisor if behind.

        Args:
            line_id: e.g. "L1".
            pieces: pieces finished so far today.
            hours: hours worked so far today.
        """
        return helpers.supervisor_output(supervisor, line_id, pieces, hours)

    def buyer_update_facts(style_id: str, day: str) -> dict:
        """The facts for the buyer update (a plain draft built from the day's data).

        Args:
            style_id: e.g. "ST-1042".
            day: YYYY-MM-DD.
        """
        subject, body = helpers.buyer_update_text(merchandiser.store, style_id, day)
        return {"subject": subject, "facts_and_plain_draft": body}

    def save_buyer_update(style_id: str, day: str, subject: str, body: str) -> dict:
        """Save the buyer update as a draft for the merchandiser. Never sends it.

        Args:
            style_id: e.g. "ST-1042".
            day: YYYY-MM-DD.
            subject: one line.
            body: the email text.
        """
        return merchandiser.save_buyer_update(style_id, day, subject, body)

    def helper(name: str, description: str, instruction: str, tools: list) -> LlmAgent:
        return LlmAgent(
            name=name,
            description=description,
            model=model,
            instruction=instruction,
            tools=tools,
            disallow_transfer_to_peers=True,
        )

    return LlmAgent(
        name="coordinator",
        model=model,
        instruction=COORDINATOR_INSTRUCTION,
        sub_agents=[
            helper(
                "inspector_helper",
                "Quality inspections: repeat defects, maintenance tickets.",
                INSPECTOR_INSTRUCTION,
                [check_inspection, tell_supervisor],
            ),
            helper(
                "supervisor_helper",
                "Line output against target; names the slowest step.",
                SUPERVISOR_INSTRUCTION,
                [check_output],
            ),
            helper(
                "merchandiser_helper",
                "Drafts the daily buyer update (never sends it).",
                MERCHANDISER_INSTRUCTION,
                [buyer_update_facts, save_buyer_update],
            ),
        ],
    )


async def _run(boxes: dict[str, HelperBox], event: dict[str, Any]) -> str:
    from google.adk.models import Gemini
    from google.adk.runners import InMemoryRunner
    from google.genai import types

    from app import gemini

    model = Gemini(model=settings.gemini_model, client=gemini.new_client())
    runner = InMemoryRunner(agent=build_coordinator(boxes, model), app_name=APP_NAME)
    session = await runner.session_service.create_session(app_name=APP_NAME, user_id="system")
    message = types.Content(role="user", parts=[types.Part(text=json.dumps(event))])
    final = ""
    try:
        async for ev in runner.run_async(user_id="system", session_id=session.id, new_message=message):
            if ev.content and ev.content.parts:
                text = "".join(p.text or "" for p in ev.content.parts if getattr(p, "text", None))
                if text:
                    final = text
    finally:
        await runner.close()
    return final


def run_with_adk(boxes: dict[str, HelperBox], event: dict[str, Any]) -> str:
    """Run the coordinator in its own event loop. Call from a worker thread, never inside a running loop."""
    return asyncio.run(_run(boxes, event))
