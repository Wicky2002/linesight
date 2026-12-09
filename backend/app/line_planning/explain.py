"""Plain-language explanation of a line plan for a supervisor (issue #3).

Gemini writes 3-4 short sentences from the numbers. If Gemini is not configured or fails,
`explain()` falls back to a sentence template, so a plan always comes with an explanation
that names the bottleneck and the change. Every number the reader sees comes from the
solver; Gemini is only asked to put those numbers into words.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from app.config import settings
from app.line_planning.balance import BalanceResult, Operation, Plan

log = logging.getLogger(__name__)

MAX_CHARS = 700

SYSTEM = """\
You explain a sewing-line plan to a line supervisor in a garment factory.
Write 3 or 4 short sentences in plain English, no jargon (never say SMV, CP-SAT,
efficiency, optimise or bottleneck; say "slowest job", "minutes per piece").
1. Say which job held the line back before, and how fast the line could go.
2. Say what moves (which jobs change station or get another person).
3. Say which job is now the slowest, and the new output per hour with the same people.
If "before" is a simple split rather than the line's current layout, say so in sentence 1
and describe the new plan instead of what moves.
Use the operation names, not ids. Use only the numbers given; do not invent any.
Never name or judge individual workers. Reply with the sentences only."""

Generate = Callable[[str, str], str]


def explain(
    result: BalanceResult,
    operations: list[Operation],
    *,
    generate: Generate | None = None,
    model: str | None = None,
) -> tuple[str, str | None]:
    """(explanation, model that wrote it); model is None when the template wrote it.

    `generate(system, prompt)` replaces the Gemini call (tests, other models); pass `model`
    to say which model it used.
    """
    names = {op.id: op.name for op in operations}
    if generate is None and not settings.gemini_api_key:
        return template(result, names), None
    try:
        text = (generate or _gemini)(SYSTEM, json.dumps(facts(result, names), indent=1)).strip()
    except Exception:
        log.warning("Gemini could not explain the line plan; using the template", exc_info=True)
        return template(result, names), None
    if not text:
        return template(result, names), None
    return _trim(text), model if generate else settings.gemini_model


def facts(result: BalanceResult, names: dict[str, str]) -> dict[str, Any]:
    """The numbers Gemini may use, with names instead of ids."""

    def plan(p: Plan) -> dict[str, Any]:
        return {
            "stations": [
                {
                    "station": s.station,
                    "jobs": [names[o] for o in s.operation_ids],
                    "people": s.workers,
                    "minutes_per_piece": s.load_min,
                }
                for s in p.assignments
            ],
            "slowest_job": names[p.bottleneck_operation_id],
            "slowest_station": p.bottleneck_station,
            "minutes_per_piece": p.cycle_time_min,
            "pieces_per_hour": int(_round(p.pieces_per_hour, 0)),
        }

    given = result.before_source == "given"
    return {
        "before_is": "the line's current layout" if given else "a simple split of the jobs in order, not the real line",
        "people_on_the_line": result.workers,
        "target_pieces_per_hour": result.target_per_hour,
        "before": plan(result.before),
        "after": plan(result.after),
        "jobs_that_move": [names[o] for o in result.moved_operation_ids] if given else None,
        "meets_target": result.meets_target,
    }


def template(result: BalanceResult, names: dict[str, str]) -> str:
    before, after = result.before, result.after
    held, slowest = names[before.bottleneck_operation_id], names[after.bottleneck_operation_id]
    before_min, after_min = _round(before.cycle_time_min, 2), _round(after.cycle_time_min, 2)
    before_hour, after_hour = _round(before.pieces_per_hour, 0), _round(after.pieces_per_hour, 0)
    short = f"That is still short of the target of {result.target_per_hour} an hour."

    if result.before_source != "given":
        sentences = [
            f"With the jobs simply split in order, {held} would hold the line back at "
            f"{before_min} minutes a piece, about {before_hour} an hour.",
            f"In the balanced plan {slowest} is the slowest job, at {after_min} minutes a piece, "
            f"so the line makes about {after_hour} an hour with {_people(result.workers)}.",
        ]
        if result.meets_target is False:
            sentences.append(short)
        return " ".join(sentences)

    sentences = [
        f"Before, {held} at station {before.bottleneck_station} held the line back at "
        f"{before_min} minutes a piece, so the line made about {before_hour} an hour."
    ]
    staffing = []
    for s in after.assignments:
        people_before = _people_before(result, s.operation_ids)
        if people_before is not None and people_before != s.workers:
            staffing.append(f"station {s.station} goes from {people_before} to {_people(s.workers)}")
        elif people_before is None and s.workers > 1:
            staffing.append(f"station {s.station} gets {_people(s.workers)}")
    if result.moved_operation_ids:
        moved = _list([names[o] for o in result.moved_operation_ids])
        sentences.append(f"The new plan moves {moved} to share the work more evenly.")
    if staffing:
        sentences.append(f"{'Also, ' if result.moved_operation_ids else 'The new plan: '}{_list(staffing)}.")
    if not result.moved_operation_ids and not staffing:
        sentences.append("The current layout is already as even as it can be, so nothing moves.")
    sentences.append(
        f"{slowest} is now the slowest job, at {after_min} minutes a piece, so output goes from about "
        f"{before_hour} to {after_hour} an hour with the same {_people(result.workers)}."
    )
    if result.meets_target is False:
        sentences.append(short)
    return " ".join(sentences)


def _people_before(result: BalanceResult, operation_ids: tuple[str, ...]) -> int | None:
    for s in result.before.assignments:
        if s.operation_ids == operation_ids:
            return s.workers
    return None


def _trim(text: str) -> str:
    """At most MAX_CHARS, cut after the last whole sentence that fits."""
    if len(text) <= MAX_CHARS:
        return text
    cut = text[:MAX_CHARS]
    end = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "))
    return cut[: end + 1] if end > 0 else cut.rsplit(" ", 1)[0] + "…"


def _round(value: float, places: int) -> str:
    """Half up, as people round (1.125 → 1.13, 52.5 → 53); format() would give 1.12 and 52."""
    step = Decimal(1).scaleb(-places)
    return str(Decimal(str(value)).quantize(step, rounding=ROUND_HALF_UP))


def _people(n: int) -> str:
    return "1 person" if n == 1 else f"{n} people"


def _list(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def _gemini(system: str, facts_json: str) -> str:
    from google import genai
    from google.genai import types

    client = genai.Client(api_key=settings.gemini_api_key, http_options=types.HttpOptions(timeout=60_000))
    response = client.models.generate_content(
        model=settings.gemini_model,
        contents=f"The plan, as JSON:\n{facts_json}",
        config=types.GenerateContentConfig(system_instruction=system, temperature=0.2),
    )
    return response.text or ""
