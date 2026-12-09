"""Hourly piece counts (the line's hourly production board) against the approved plan's target.

The supervisor records the pieces each line finished in each hour (08:00 means 08:00-08:59).
Recording an hour again replaces it, so a correction never double-counts. A window only counts
when every hour in it was recorded: a forgotten entry must not look like zero output.
"""

from __future__ import annotations

from typing import Any

from app.db import Doc, Store, now_iso
from app.line_planning.service import current_plan

FIRST_HOUR, LAST_HOUR = 6, 22


def output_id(line_id: str, day: str, hour: int) -> str:
    return f"out-{line_id}-{day}-{hour:02d}"


def record_output(store: Store, line_id: str, day: str, hour: int, pieces: int, by: str | None) -> Doc:
    line = store.get("lines", line_id) or {}
    doc_id = output_id(line_id, day, hour)
    old = store.get("output_logs", doc_id)
    return store.set(
        "output_logs",
        doc_id,
        {
            "line_id": line_id,
            "style_id": line.get("current_style_id"),
            "date": day,
            "hour": hour,
            "pieces": pieces,
            "by": by,
            "created_at": (old or {}).get("created_at") or now_iso(),
            "updated_at": now_iso(),
        },
    )


def hourly(store: Store, line_id: str, day: str) -> dict[int, int]:
    logs = [d for d in store.query("output_logs", where=[("date", "==", day)]) if d.get("line_id") == line_id]
    return {int(d["hour"]): int(d["pieces"]) for d in logs}


def output_vs_target(
    store: Store,
    line_id: str,
    day: str,
    hours: int = 1,
    end_hour: int | None = None,
    counts: dict[int, int] | None = None,
) -> dict[str, Any]:
    """Average pieces an hour over the last `hours` recorded hours ending at `end_hour`, as % of target."""
    counts = hourly(store, line_id, day) if counts is None else counts
    plan = current_plan(store, line_id)
    target = (plan or {}).get("target_per_hour")
    result: dict[str, Any] = {
        "line_id": line_id,
        "date": day,
        "hours": hours,
        "target_per_hour": target,
        "per_hour": None,
        "pct_of_target": None,
        "window": [],
    }
    if not counts:
        result["reason"] = "no hourly output recorded"
        return result
    end = max(counts) if end_hour is None else end_hour
    window = list(range(end - hours + 1, end + 1))
    result["window"] = window
    if any(h not in counts for h in window):
        result["reason"] = f"hours {', '.join(f'{h:02d}:00' for h in window if h not in counts)} not recorded"
        return result
    per_hour = sum(counts[h] for h in window) / hours
    result["per_hour"] = round(per_hour, 1)
    if not target:
        result["reason"] = "no approved line plan with a target"
        return result
    result["pct_of_target"] = round(100 * per_hour / target, 1)
    return result


def day_total(store: Store, line_id: str, day: str) -> tuple[int, int]:
    """(pieces, hours recorded) for a line on a day."""
    counts = hourly(store, line_id, day)
    return sum(counts.values()), len(counts)
