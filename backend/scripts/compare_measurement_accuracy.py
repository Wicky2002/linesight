"""Compare LineSight measurements with tape measurements (#10) and optionally write the results page.

Usage (from repo root, backend venv active):

    python backend/scripts/compare_measurement_accuracy.py               # real data in samples/photos/
    python backend/scripts/compare_measurement_accuracy.py --write-docs  # also docs/results/measurement.md
    python backend/scripts/compare_measurement_accuracy.py --example     # made-up example files (format check)
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_BACKEND = Path(__file__).resolve().parents[1]
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

from app.measurement.accuracy import (  # noqa: E402
    DEFAULT_LINESIGHT_JSON,
    DEFAULT_TAPE_CSV,
    EXAMPLE_LINESIGHT_JSON,
    EXAMPLE_TAPE_CSV,
    compare_to_tape,
    is_example_source,
    load_linesight_json,
    load_tape_csv,
    write_results_md,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tape", type=Path, default=None, help="Path to the tape CSV")
    parser.add_argument("--linesight", type=Path, default=None, help="Path to the LineSight JSON")
    parser.add_argument("--example", action="store_true", help="Use the made-up example files")
    parser.add_argument("--write-docs", action="store_true", help="Write docs/results/measurement.md")
    parser.add_argument("--json", action="store_true", help="Print the full JSON report")
    args = parser.parse_args()

    tape_path = args.tape or (EXAMPLE_TAPE_CSV if args.example else DEFAULT_TAPE_CSV)
    ls_path = args.linesight or (EXAMPLE_LINESIGHT_JSON if args.example else DEFAULT_LINESIGHT_JSON)
    for path in (tape_path, ls_path):
        if not path.exists():
            print(f"{path} does not exist yet. See samples/photos/README.md, or try --example.", file=sys.stderr)
            return 2

    example = is_example_source(ls_path)
    report = compare_to_tape(load_tape_csv(tape_path), load_linesight_json(ls_path), is_example=example)
    if example:
        print("EXAMPLE DATA, NOT MEASURED: these numbers are made up.")
    if args.json:
        print(json.dumps(report.to_dict(), indent=2))
    else:
        print(report.message)
        for name, mae in report.mean_abs_error_by_point.items():
            print(f"  {name}: {mae:.2f} cm")
        if report.faulty:
            f = report.faulty
            failed = f["failed_measurements"]
            print(f"Faulty demo: spec={f['spec_status']} failed={failed} ok={f['fails_for_right_reasons']}")

    if args.write_docs:
        print(f"Wrote {write_results_md(report)}")

    if report.faulty and not report.faulty.get("fails_for_right_reasons"):
        print("WARNING: the faulty demo garment did not fail for the expected reason", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
