"""Plain-language request -> workflow JSON (Gemini, schema-enforced) -> readable summary."""

from __future__ import annotations

from dataclasses import dataclass, field

from pydantic import ValidationError

from app import gemini
from app.db import Store
from app.workflows.schema import TOOLS, Workflow, gemini_schema

SYSTEM = """You turn a garment factory manager's request into a workflow JSON object.

Triggers:
- schedule: runs at `time` (24-hour HH:MM, factory local time) on `days`. A scheduled run
  looks at the previous full day. Use it for daily reports and daily checks.
- event "inspection.completed": runs each time an inline quality inspection is saved.
- event "batch.measured": runs each time a batch finishes its final measurement check.

Metrics for conditions (percentages are numbers from 0 to 100):
- defect_rate: percent of inline-inspected pieces that failed, per line, for the day so far.
- batch_pass_rate: percent of measured pieces in a batch that were within tolerance.
- batch_status: the batch result, compared with == or != against pass, fail or check_by_hand.
Set line_id only when the request names a line. "Defects above 3%" means defect_rate > 3.

Tools (the ONLY actions that exist):
{tools}

Roles: manager, supervisor, inspector (quality), engineer, merchandiser, maintenance. "Me" is the manager.
Emailing or updating the BUYER is supported: it is always send_email with to_role "merchandiser"
(the merchandiser owns the buyer relationship and the email waits for approval). Never list
"email the buyer" or "contact the buyer" as unsupported.
Lines in this factory: {lines}

Rules:
- Use only the tools above. If any part of the request needs something else (another app,
  ordering, changing pay, editing data, unknown people), list it briefly in `unsupported` and
  leave it out of the workflow. Never invent tools.
- Never build anything that tracks, ranks, scores or punishes an individual worker: list it
  in `unsupported`.
- A daily report is a schedule trigger with no conditions and one send_report action.
- Set needs_approval to true when any action is send_email or hold_batch.
- Write `name` (max 6 words) and `description` (one sentence) in plain English.
"""


class WorkflowRejected(ValueError):
    def __init__(self, message: str, unsupported: list[str] | None = None) -> None:
        super().__init__(message)
        self.unsupported = unsupported or []


@dataclass
class Draft:
    workflow: Workflow
    summary: str
    warnings: list[str] = field(default_factory=list)


def _tools_text() -> str:
    return "\n".join(
        f"- {name}: {t['description']}{' (needs approval)' if t['big'] else ''}" for name, t in TOOLS.items()
    )


def draft_workflow(request: str, store: Store) -> Draft:
    request = request.strip()
    if not request:
        raise WorkflowRejected("Type what you want the workflow to do.")
    lines = store.query("lines")
    lines_text = ", ".join(f"{ln['id']} ({ln['name']})" for ln in lines) or "none set up"
    system = SYSTEM.format(tools=_tools_text(), lines=lines_text)

    data = gemini.generate_json([request], gemini_schema(), system=system)

    unsupported = [u for u in data.get("unsupported") or [] if str(u).strip()]
    if unsupported:
        raise WorkflowRejected("LineSight can't do part of this request.", unsupported)
    try:
        wf = Workflow.model_validate(data.get("workflow") or {})
    except ValidationError as exc:
        problems = "; ".join(e["msg"].removeprefix("Value error, ") for e in exc.errors())
        raise WorkflowRejected(f"The draft workflow was not valid: {problems}") from exc

    warnings = []
    known = {ln["id"] for ln in lines}
    for c in wf.conditions:
        if c.line_id and c.line_id not in known:
            warnings.append(f"Line '{c.line_id}' does not exist; known lines: {', '.join(sorted(known))}.")
    return Draft(workflow=wf, summary=summarize(wf), warnings=warnings)


_DAY_NAMES = {
    "mon": "Mon",
    "tue": "Tue",
    "wed": "Wed",
    "thu": "Thu",
    "fri": "Fri",
    "sat": "Sat",
    "sun": "Sun",
}
_EVENT_TEXT = {
    "inspection.completed": "an inline inspection is saved",
    "batch.measured": "a batch finishes final measurement",
}
_METRIC_TEXT = {"defect_rate": "defect rate", "batch_pass_rate": "batch pass rate", "batch_status": "batch result"}
_OP_TEXT = {">": "above", ">=": "at or above", "<": "below", "<=": "at or below", "==": "is", "!=": "is not"}
_ROLE_TEXT = {
    "manager": "you (manager)",
    "supervisor": "the line supervisor",
    "inspector": "the quality inspector",
    "engineer": "the industrial engineer",
    "merchandiser": "the merchandiser",
    "maintenance": "maintenance",
}


def summarize(wf: Workflow) -> str:
    """A few plain lines the manager reads before saying yes."""
    t = wf.trigger
    if t.type == "schedule":
        days = "every day" if len(t.days) == 7 else ", ".join(_DAY_NAMES[d] for d in t.days)
        when = f"When: {days} at {t.time}, looking at the previous day."
    else:
        when = f"When: each time {_EVENT_TEXT[t.event]}."

    if wf.conditions:
        parts = []
        for c in wf.conditions:
            target = c.status if c.metric == "batch_status" else f"{c.value:g}%"
            scope = f" on {c.line_id}" if c.line_id else ""
            parts.append(f"{_METRIC_TEXT[c.metric]}{scope} is {_OP_TEXT[c.op]} {target}".replace("is is", "is"))
        joiner = " and " if wf.match == "all" else " or "
        check = "If: " + joiner.join(parts) + "."
    else:
        check = "If: always (no conditions)."

    acts = []
    for a in wf.actions:
        who = _ROLE_TEXT.get(a.to_role or "", "")
        if a.tool == "send_report":
            acts.append(f"send the daily report to {who}")
        elif a.tool == "send_alert":
            acts.append(f"alert {who}" + (f" by {a.channel}" if a.channel else ""))
        elif a.tool == "send_email":
            acts.append(f"email {who}")
        elif a.tool == "hold_batch":
            acts.append("put the batch on hold")
        elif a.tool == "create_ticket":
            acts.append("open a maintenance ticket")
    then = "Then: " + ", then ".join(acts) + "."

    approval = (
        "Approval: a person approves before it acts." if wf.needs_approval else "Approval: not needed (messages only)."
    )
    return "\n".join([when, check, then, approval])
