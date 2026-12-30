"""Plain-language request -> workflow JSON (Gemini, schema-enforced) -> readable summary."""

from __future__ import annotations

from dataclasses import dataclass, field

from pydantic import ValidationError

from app import gemini
from app.db import Store
from app.workflows.schema import SELF_FILTERING, TOOLS, Workflow, gemini_schema

SYSTEM = """You turn a garment factory manager's request into a workflow JSON object.

Triggers:
- schedule: runs at `time` (24-hour HH:MM, factory local time) on `days`. A scheduled run
  looks at the previous full day. Use it for daily reports and daily checks.
- event "inspection.completed": runs each time an inline quality inspection is saved.
- event "batch.measured": runs each time a batch finishes its final measurement check.
- event "output.logged": runs each time a supervisor records the pieces a line made in an hour.
- event "style.started": runs when a line starts making a new style.

Metrics for conditions (percentages are numbers from 0 to 100):
- defect_rate: percent of inline-inspected pieces that failed, per line, for the day so far; with
  `hours`, only the last N hours ("passes 3% within an hour" means defect_rate > 3 with hours 1).
- repeat_defect: how many of a line's latest failed pieces in a row have the same defect type from
  the same step (inspection.completed only). "The same defect from the same step 3 times in a row"
  means repeat_defect >= 3.
- batch_pass_rate: percent of measured pieces in a batch that were within tolerance.
- batch_status: the batch result, compared with == or != against pass, fail or check_by_hand.
- output_vs_target: a line's average pieces an hour over the last `hours` recorded hours, as a
  percent of its approved plan's target (100 = on target). "Under 80% of target for 2 hours"
  means output_vs_target < 80 with hours 2.
Set line_id only when the request names a line. "Defects above 3%" means defect_rate > 3.

Tools (the ONLY actions that exist):
{tools}

Roles: manager, supervisor, inspector (quality), engineer, merchandiser, maintenance. "Me" is the manager.
Emailing or updating the BUYER is supported: it is always send_email with to_role "merchandiser"
(the merchandiser owns the buyer relationship and the email waits for approval). Never list
"email the buyer" or "contact the buyer" as unsupported.
Lines in this factory: {lines}

Language: the request may be in English, Sinhala or Tamil, in Sinhala or Tamil typed with English
letters (Singlish, Tanglish), or a mix. Work out what it means in English first, then apply the
same rules. Number words count as numbers:
- one hour = පැයක් / පැය එකක් / payak / ஒரு மணி நேரம் / oru mani neram -> hours 1;
  two hours = පැය දෙකක් / paya dekak / இரண்டு மணி நேரம் -> hours 2.
- half past = හමාර / hamara, e.g. උදේ හතහමාරට -> 07:30. ஏழரை மணி -> 07:30 (அரை / arai = half past).
- morning = උදේ / ude / காலை / kaalai. evening = හවස / hawasa / மாலை / maalai, so හවස හයට -> 18:00.
- defects = දෝෂ / dosha / குறைபாடு / kuraipaadu. fails = අසමත් / தோல்வி. batch = කාණ්ඩය / தொகுதி.
- supervisor = සුපර්වයිසර් / අධීක්ෂක / மேற்பார்வையாளர். maintenance = නඩත්තු / பராமரிப்பு.
- above = ට වඩා වැඩි / ஐ தாண்டினால். below = ට වඩා අඩු / க்கும் குறைவாக.
- stop the line = ලයින් එක නවත්වන්න / லைனை நிறுத்தவும்: no tool does this, so it is unsupported.

Rules:
- Use only the tools above. If any part of the request needs something else (another app,
  ordering, changing pay, editing data, unknown people), list it briefly in `unsupported` and
  leave it out of the workflow. Never invent tools.
- Never build anything that tracks, ranks, scores or punishes an individual worker: list it
  in `unsupported`.
- A daily report is a schedule trigger with no conditions and one send_report action.
- Set needs_approval to true when any action is send_email, hold_batch or rebalance_line.
- "Find out why", "what is causing the defects", "root cause" -> find_cause (to_role: who should
  hear it). On inspection.completed it needs no conditions: it only explains failed pieces.
- "Re-plan / rebalance the line when it falls behind" -> event output.logged, condition
  output_vs_target, action rebalance_line (a manager approves the new plan).
- "Warn if an order won't make its date", "shipment risk" -> check_shipments (to_role
  merchandiser unless named); usually a daily schedule, or batch.measured. No conditions needed.
- "When a new style starts, schedule time studies within N days" -> event style.started,
  action schedule_time_studies with days N and to_role engineer.
- Include every action the request asks for; `actions` is empty only when all of it is unsupported.
- Write `name` (max 6 words), `description` (one sentence) and `unsupported` in {written_in}.
"""


# What the manager reads back. The request itself may be in any of these, whatever the choice here.
WRITTEN_IN = {
    "en": "plain English",
    "si": "plain, everyday Sinhala, in Sinhala script (keep line ids and words like SMV as they are)",
    "ta": "plain, everyday Tamil, in Tamil script (keep line ids and words like SMV as they are)",
}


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


def _problems(exc: ValidationError) -> str:
    return "; ".join(
        f"{'.'.join(str(p) for p in e['loc'])}: {e['msg'].removeprefix('Value error, ')}".removeprefix(": ")
        for e in exc.errors()
    )


def _ask(request: str, system: str) -> Workflow:
    """One Gemini call. Raises WorkflowRejected for unsupported parts, ValidationError for a bad draft."""
    data = gemini.generate_json([request], gemini_schema(), system=system)
    unsupported = [u for u in data.get("unsupported") or [] if str(u).strip()]
    if unsupported:
        raise WorkflowRejected("LineSight can't do part of this request.", unsupported)
    return Workflow.model_validate(data.get("workflow") or {})


def draft_workflow(request: str, store: Store, language: str = "en") -> Draft:
    request = request.strip()
    if not request:
        raise WorkflowRejected("Type what you want the workflow to do.")
    lines = store.query("lines")
    lines_text = ", ".join(f"{ln['id']} ({ln['name']})" for ln in lines) or "none set up"
    system = SYSTEM.format(tools=_tools_text(), lines=lines_text, written_in=WRITTEN_IN[language])

    try:
        wf = _ask(request, system)
    except ValidationError as exc:
        # One more try, told what was wrong. The second answer goes through the same checks.
        retry = (
            f"{request}\n\n(Your last answer to this request was not valid: {_problems(exc)}. "
            "Read the request again and correct it.)"
        )
        try:
            wf = _ask(retry, system)
        except ValidationError as again:
            raise WorkflowRejected(f"The draft workflow was not valid: {_problems(again)}") from again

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
    "output.logged": "a supervisor records a line's hourly output",
    "style.started": "a line starts a new style",
}
_METRIC_TEXT = {
    "defect_rate": "defect rate",
    "batch_pass_rate": "batch pass rate",
    "batch_status": "batch result",
    "output_vs_target": "output",
    "repeat_defect": "the same defect from the same step",
}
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
            if c.metric == "repeat_defect":
                scope = f" on {c.line_id}" if c.line_id else ""
                parts.append(f"the same defect comes from the same step{scope} {c.value:g} times in a row")
                continue
            if c.metric == "defect_rate" and c.hours:
                target += f" over the last {c.hours} hour{'s' if c.hours != 1 else ''}"
            if c.metric == "output_vs_target":
                target += f" of target, averaged over {c.hours or 1} hour{'s' if (c.hours or 1) != 1 else ''}"
            scope = f" on {c.line_id}" if c.line_id else ""
            parts.append(f"{_METRIC_TEXT[c.metric]}{scope} is {_OP_TEXT[c.op]} {target}".replace("is is", "is"))
        joiner = " and " if wf.match == "all" else " or "
        check = "If: " + joiner.join(parts) + "."
    elif any(a.tool in SELF_FILTERING for a in wf.actions):
        check = "If: always; the tools below decide what is worth saying."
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
        elif a.tool == "find_cause":
            acts.append(f"find why the step makes defects (time study, line plan, tickets) and tell {who}")
        elif a.tool == "rebalance_line":
            acts.append("draft a new line plan with measured SMVs for a manager to approve")
        elif a.tool == "check_shipments":
            acts.append(f"forecast every open order and warn {who} about late or tight ones")
        elif a.tool == "schedule_time_studies":
            acts.append(
                f"schedule a time study of each step not studied recently, due in {a.days} working days, and tell {who}"
            )
    then = "Then: " + ", then ".join(acts) + "."

    approval = (
        "Approval: a person approves before it acts."
        if wf.needs_approval
        else "Approval: not needed (messages and read-only checks only)."
    )
    return "\n".join([when, check, then, approval])
