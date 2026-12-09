"""Build a re-plan request for a line that is behind: same people, same target, MEASURED times.

A line usually falls behind because the plan's standard SMVs are not what the steps really
take. So each step uses its latest time study on this line (last 30 days) when there is one,
and its standard SMV otherwise. `sources` says which, for the manager approving the plan.
"""

from __future__ import annotations

from app.db import Store
from app.insights.causes import latest_study
from app.line_planning.service import PlanError, PlanRequest, current_plan


def rebalance_request(store: Store, line_id: str, day: str) -> tuple[PlanRequest, dict[str, str]]:
    line = store.get("lines", line_id)
    if not line:
        raise PlanError(f"Line {line_id} not found", 404)
    style_id = line.get("current_style_id")
    if not style_id:
        raise PlanError(f"{line_id} has no current style")
    plan = current_plan(store, line_id, style_id)
    workers = sum(s.get("workers", 1) for s in (plan or {}).get("assignments") or []) or int(line.get("workers") or 0)
    if workers < 1:
        raise PlanError(f"{line_id} has no workers recorded")
    ops = sorted(store.query("operations", where=[("style_id", "==", style_id)]), key=lambda o: o.get("sequence", 0))
    if not ops:
        raise PlanError(f"Style {style_id} has no operations")

    operations, sources = [], {}
    for op in ops:
        study = latest_study(store, style_id, op["id"], line_id, day)
        if study and study.get("line_id") == line_id and study.get("smv"):
            operations.append((op["id"], float(study["smv"])))
            sources[op["id"]] = f"time study {study['id']} ({study['smv']:.2f} min)"
        else:
            operations.append((op["id"], float(op["smv"])))
            sources[op["id"]] = f"standard ({op['smv']:.2f} min)"
    target = (plan or {}).get("target_per_hour")
    return PlanRequest(
        style_id=style_id, line_id=line_id, workers=workers, operations=operations, target_per_hour=target
    ), sources
