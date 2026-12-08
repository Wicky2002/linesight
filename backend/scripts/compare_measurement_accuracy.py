"""Compare LineSight measurements to tape.csv and optionally write docs/results.md.

Usage (from repo root, backend venv active):

    python backend/scripts/compare_measurement_accuracy.py
    python backend/scripts/compare_measurement_accuracy.py --write-docs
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
    compare_to_tape,
    load_linesight_json,
    load_tape_csv,
    write_results_md,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tape", type=Path, default=None, help="Path to tape.csv")
    parser.add_argument("--linesight", type=Path, default=None, help="Path to LineSight JSON")
    parser.add_argument("--write-docs", action="store_true", help="Write docs/results.md")
    parser.add_argument("--json", action="store_true", help="Print full JSON report")
    args = parser.parse_args()

    tape = load_tape_csv(args.tape)
    linesight = load_linesight_json(args.linesight)
    report = compare_to_tape(tape, linesight)

    if args.json:
        print(json.dumps(report.to_dict(), indent=2))
    else:
        print(report.message)
        print("Per-point MAE (cm):")
        for name, mae in report.mean_abs_error_by_point.items():
            print(f"  {name}: {mae:.2f}")
        if report.faulty:
            print(
                "Faulty demo:",
                f"spec={report.faulty['spec_status']}",
                f"failed={report.faulty['failed_measurements']}",
                f"stain={report.faulty['stain_detected']}",
                f"ok={report.faulty['fails_for_right_reasons']}",
            )

    if args.write_docs:
        path = write_results_md(report)
        print(f"Wrote {path}")

    if report.faulty and not report.faulty.get("fails_for_right_reasons"):
        print("WARNING: faulty demo did not fail for the expected reasons", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
