"""Balance a line from a JSON file and print before → after with the explanation.

Run from the repo root:
    python backend/scripts/line_plan.py samples/line-planning/ST-1043-polo.json
    python backend/scripts/line_plan.py samples/line-planning/ST-1043-polo.json --workers 7 --no-precedence

The explanation comes from Gemini when GEMINI_API_KEY is set, otherwise from a template.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.line_planning.balance import LinePlanError, Operation, Plan, balance  # noqa: E402
from app.line_planning.explain import explain  # noqa: E402


def show(title: str, plan: Plan, names: dict[str, str]) -> None:
    speed = f"{plan.cycle_time_min:.2f} min/piece, {plan.pieces_per_hour:.0f}/hour"
    print(f"{title}: {speed}, efficiency {plan.efficiency:.0%}")
    for s in plan.assignments:
        marker = "  ← slowest" if s.station == plan.bottleneck_station else ""
        jobs = ", ".join(names[o] for o in s.operation_ids)
        print(f"  station {s.station}: {s.load_min:.2f} min  ({s.workers} × person) {jobs}{marker}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("style", type=Path)
    parser.add_argument("--workers", type=int, help="override the number of workers")
    parser.add_argument("--no-precedence", action="store_true", help="ignore the precedence rules")
    args = parser.parse_args()

    spec = json.loads(args.style.read_text())
    ops = [
        Operation(id=o["id"], name=o["name"], smv=o["smv"], sequence=o.get("sequence", 0), machine=o.get("machine"))
        for o in spec["operations"]
    ]
    workers = spec["workers"] if args.workers is None else args.workers
    current = spec.get("current") if workers == spec["workers"] else None
    try:
        started = time.perf_counter()
        result = balance(
            ops,
            workers,
            target_per_hour=spec.get("target_per_hour"),
            precedence=[] if args.no_precedence else [tuple(p) for p in spec.get("precedence", [])],
            current=current["stations"] if current else None,
            current_workers=current.get("workers") if current else None,
        )
        solved = time.perf_counter() - started
    except LinePlanError as exc:
        print(f"Cannot plan: {exc}", file=sys.stderr)
        return 1

    names = {op.id: op.name for op in ops}
    show(f"Before ({result.before_source} layout)", result.before, names)
    show("After", result.after, names)
    text, model = explain(result, ops)
    print(f"\nSolved in {solved:.2f}s ({'optimal' if result.optimal else 'best found in time'}).")
    print(f"Explanation ({model or 'template'}):\n{text}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
