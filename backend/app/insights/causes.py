"""Why does a step make defects? Follow the evidence across modules.

    quality      which step the failed pieces trace back to, and which defects
    time study   is that step done faster or slower than its standard, or unevenly?
    line plan    is that step's station the bottleneck (people under pressure)? Does the
                 plan use an SMV lower than the measured one?
    maintenance  is a ticket open on that step's machine?

Every cause carries the numbers behind it. This is rules over stored data, not a language
model, so the numbers are exact and the same data always gives the same answer. Steps,
machines and lines only: never individual workers.
"""

from __future__ import annotations

import statistics
from collections import Counter
from datetime import date, timedelta
from typing import Any

from app.db import Doc, Store
from app.line_planning.service import current_plan

RUSH_PACE = 1.15  # 15 % faster than the standard: quality usually suffers
SLOW_PACE = 0.85  # 15 % slower: the method or the machine is fighting the operator
UNEVEN_CV = 0.15  # cycle times vary by more than 15 %: no settled method
LOADED = 0.95  # a station at 95 % of the line's cycle time has no slack
SMV_GAP = 0.10  # measured SMV 10 % above the plan's: the plan underestimates the work
STUDY_MAX_AGE_DAYS = 30
DEFAULT_ALLOWANCE = 0.15


def _cycles(study: Doc) -> list[float]:
    out = []
    for c in study.get("cycles") or []:
        if c.get("excluded"):
            continue
        d = c.get("duration_s")
        if d is None and c.get("end_s") is not None:
            d = c["end_s"] - c.get("start_s", 0)
        if d:
            out.append(float(d))
    return out


def latest_study(store: Store, style_id: str, operation_id: str, line_id: str, day: str) -> Doc | None:
    """Newest time study of this step up to `day` (and no older than 30 days); this line's first."""
    oldest = (date.fromisoformat(day) - timedelta(days=STUDY_MAX_AGE_DAYS)).isoformat()
    studies = [
        s
        for s in store.query("time_studies", where=[("operation_id", "==", operation_id)])
        if s.get("style_id") == style_id and oldest <= (s.get("date") or "") <= day
    ]
    if not studies:
        return None
    return max(studies, key=lambda s: (s.get("line_id") == line_id, s.get("date", ""), s.get("created_at", "")))


def find_causes(store: Store, line_id: str, day: str, operation_id: str | None = None) -> dict[str, Any]:
    inspections = [i for i in store.query("inspections", where=[("date", "==", day)]) if i.get("line_id") == line_id]
    failed = [i for i in inspections if i.get("result") == "fail"]
    by_step = Counter(i.get("likely_operation_id") for i in failed if i.get("likely_operation_id"))
    base = {"line_id": line_id, "date": day, "inspections": len(inspections), "failed": len(failed)}
    if operation_id is None:
        if not by_step:
            return {
                **base,
                "status": "no_defects",
                "causes": [],
                "evidence": [],
                "summary": f"No failed pieces traced to a step on {line_id} on {day}.",
            }
        operation_id = by_step.most_common(1)[0][0]

    op = store.get("operations", operation_id) or {}
    name = op.get("name", operation_id)
    style_id = op.get("style_id")
    step_fails = [i for i in failed if i.get("likely_operation_id") == operation_id]
    defects = Counter(
        d.get("type")
        for i in step_fails
        for d in i.get("defects", [])
        if d.get("likely_operation_id") in (None, operation_id)
    )
    defect_text = ", ".join(f"{str(t).replace('_', ' ')} x{n}" for t, n in defects.most_common())
    evidence: list[dict[str, Any]] = [
        {
            "source": "quality",
            "text": f"{len(step_fails)} of {len(failed)} failed pieces trace back to {name}"
            + (f" ({defect_text})" if defects else "")
            + f", out of {len(inspections)} checked.",
            "numbers": {
                "step_fails": len(step_fails),
                "failed": len(failed),
                "checked": len(inspections),
                "defects": dict(defects),
            },
        }
    ]
    causes: list[dict[str, Any]] = []

    # --- time study ---------------------------------------------------------------------
    study = latest_study(store, style_id, operation_id, line_id, day) if style_id else None
    measured_smv = None
    if study and op.get("smv"):
        allowance = study.get("allowance", DEFAULT_ALLOWANCE)
        normal_min = op["smv"] / (1 + allowance)  # the standard's work content at 100 % pace
        observed = study.get("observed_min")
        cycles = _cycles(study)
        cv = statistics.pstdev(cycles) / statistics.mean(cycles) if len(cycles) >= 2 else None
        measured_smv = study.get("smv")
        pace = normal_min / observed if observed else None
        where = "this line" if study.get("line_id") == line_id else f"line {study.get('line_id')}"
        evidence.append(
            {
                "source": "time_study",
                "text": f"Time study {study['id']} ({study.get('date')}, {where}): one piece takes "
                f"{observed:.2f} min against a standard of {normal_min:.2f} min"
                + (f", so the step runs at {pace:.0%} of standard pace" if pace else "")
                + (f"; cycle times vary by {cv:.0%}" if cv is not None else "")
                + ".",
                "numbers": {
                    "time_study_id": study["id"],
                    "observed_min": observed,
                    "standard_min": round(normal_min, 3),
                    "pace": round(pace, 3) if pace else None,
                    "cycle_cv": round(cv, 3) if cv is not None else None,
                },
            }
        )
        if pace and pace >= RUSH_PACE:
            causes.append(
                {
                    "cause": "rushing",
                    "title": f"{name} is done {pace - 1:.0%} faster than its standard",
                    "why": "Pieces sewn faster than the method allows skip stitches and pucker seams.",
                    "suggestion": f"Retrain {name} on the standard method and hold the pace to the standard "
                    f"({normal_min:.2f} min a piece); check that hourly targets aren't pushing speed.",
                    "score": 3 + (pace - RUSH_PACE) * 10,
                }
            )
        elif pace and pace <= SLOW_PACE:
            causes.append(
                {
                    "cause": "struggling",
                    "title": f"{name} takes {1 / pace - 1:.0%} longer than its standard",
                    "why": "A step that is much slower than standard usually fights its machine or method.",
                    "suggestion": f"Have maintenance check the {op.get('machine', 'machine')} and the engineer "
                    "review the method at this step.",
                    "score": 2.5 + (SLOW_PACE - pace) * 10,
                }
            )
        if cv is not None and cv >= UNEVEN_CV:
            causes.append(
                {
                    "cause": "uneven_method",
                    "title": f"Cycle times at {name} vary by {cv:.0%}",
                    "why": "Uneven cycles mean there is no settled way of doing the step.",
                    "suggestion": f"Show the standard method for {name} again and film a new time study.",
                    "score": 2 + (cv - UNEVEN_CV) * 10,
                }
            )
    else:
        evidence.append(
            {
                "source": "time_study",
                "text": f"No time study of {name} in the last {STUDY_MAX_AGE_DAYS} days.",
                "numbers": {},
            }
        )
        causes.append(
            {
                "cause": "no_time_study",
                "title": f"{name} has no recent time study",
                "why": "Without one, LineSight can't tell whether the step is rushed or struggling.",
                "suggestion": f"Film a 1-2 minute time study of {name} on {line_id}.",
                "score": 1,
            }
        )

    # --- line plan ----------------------------------------------------------------------
    plan = current_plan(store, line_id, style_id)
    if plan:
        smv = {o["id"]: o.get("smv") for o in plan.get("operations") or []}
        smv.update(
            {
                o["id"]: o.get("smv")
                for o in store.query("operations", where=[("style_id", "==", style_id)])
                if o["id"] not in smv
            }
        )
        loads = []
        station = None
        for s in plan.get("assignments") or []:
            load = sum(smv.get(o) or 0 for o in s.get("operation_ids", [])) / max(s.get("workers", 1), 1)
            loads.append(load)
            if operation_id in s.get("operation_ids", []):
                station = (s, load)
        cycle = max(loads) if loads else None
        if station and cycle:
            s, load = station
            share = load / cycle
            evidence.append(
                {
                    "source": "line_plan",
                    "text": f"In the approved plan {plan['id']}, {name} is at station {s.get('station')} "
                    f"with {s.get('workers', 1)} worker(s), loaded to {share:.0%} of the line's cycle time.",
                    "numbers": {
                        "line_plan_id": plan["id"],
                        "station": s.get("station"),
                        "load_min": round(load, 3),
                        "cycle_min": round(cycle, 3),
                        "load_share": round(share, 3),
                    },
                }
            )
            if share >= LOADED:
                causes.append(
                    {
                        "cause": "overloaded_station",
                        "title": f"{name}'s station is the line's {'bottleneck' if share >= 0.999 else 'busiest'}",
                        "why": "A station with no slack is where people hurry to keep up.",
                        "suggestion": f"Draft a new line plan that moves work off station {s.get('station')}.",
                        "score": 2 + share,
                    }
                )
            plan_smv = smv.get(operation_id)
            if measured_smv and plan_smv and measured_smv > plan_smv * (1 + SMV_GAP):
                causes.append(
                    {
                        "cause": "plan_underestimates",
                        "title": f"The plan gives {name} {plan_smv:.2f} min but it measures {measured_smv:.2f} min",
                        "why": "The station has more work than the plan thinks, so it can't keep up at standard pace.",
                        "suggestion": "Re-plan the line with the measured SMV.",
                        "score": 2.2 + (measured_smv / plan_smv - 1) * 5,
                    }
                )

    # --- maintenance ---------------------------------------------------------------------
    tickets = [
        t for t in store.query("tickets", where=[("operation_id", "==", operation_id)]) if t.get("line_id") == line_id
    ]
    open_tickets = [t for t in tickets if t.get("status") == "open"]
    if open_tickets:
        t = open_tickets[0]
        evidence.append(
            {
                "source": "maintenance",
                "text": f"Maintenance ticket {t.get('id', '')} is open on {name} since {t.get('date')}.",
                "numbers": {"ticket_id": t.get("id"), "open": len(open_tickets)},
            }
        )
        causes.append(
            {
                "cause": "machine",
                "title": f"The machine at {name} has an open maintenance ticket",
                "why": "Defects keep coming from a step whose machine is waiting for repair.",
                "suggestion": "Ask maintenance to close the ticket before the next shift.",
                "score": 2.8,
            }
        )

    causes.sort(key=lambda c: -c["score"])
    for c in causes:
        c["score"] = round(c["score"], 2)
    top = causes[0]["title"] if causes else "no clear cause in the data"
    summary = f"{line_id}, {day}: {len(step_fails)} failed pieces trace to {name}. Most likely: {top}." + (
        f" Next: {causes[0]['suggestion']}" if causes else ""
    )
    return {
        **base,
        "status": "ok",
        "operation_id": operation_id,
        "operation": name,
        "style_id": style_id,
        "evidence": evidence,
        "causes": causes,
        "summary": summary,
    }
