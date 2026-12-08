"""Compare LineSight measurements to tape-measure ground truth."""

from __future__ import annotations

import csv
import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from app.measurement.points import MEASUREMENT_NAMES
from app.measurement.spec import SizeChart, check_garment, load_size_chart

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_TAPE_CSV = REPO_ROOT / "samples" / "photos" / "tape.csv"
DEFAULT_LINESIGHT_JSON = REPO_ROOT / "samples" / "photos" / "linesight_measurements.json"
DEFAULT_RESULTS_MD = REPO_ROOT / "docs" / "results.md"


@dataclass
class GarmentTape:
    garment_id: str
    measurements: dict[str, float]
    notes: str = ""


@dataclass
class GarmentLineSight:
    garment_id: str
    measurements: dict[str, float]
    time_s: float | None = None
    defects: dict[str, Any] = field(default_factory=dict)
    source_status: dict[str, str] = field(default_factory=dict)


@dataclass
class PointError:
    garment_id: str
    name: str
    tape_cm: float
    linesight_cm: float
    abs_error_cm: float


@dataclass
class AccuracyReport:
    n_garments: int
    mean_abs_error_cm: float
    mean_abs_error_by_point: dict[str, float]
    mean_time_s: float | None
    per_garment_errors: list[PointError]
    faulty: dict[str, Any] | None
    message: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "n_garments": self.n_garments,
            "mean_abs_error_cm": self.mean_abs_error_cm,
            "mean_abs_error_by_point": self.mean_abs_error_by_point,
            "mean_time_s": self.mean_time_s,
            "per_garment_errors": [asdict(e) for e in self.per_garment_errors],
            "faulty": self.faulty,
            "message": self.message,
        }


def load_tape_csv(path: Path | str | None = None) -> list[GarmentTape]:
    path = Path(path) if path else DEFAULT_TAPE_CSV
    with path.open(newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    garments: list[GarmentTape] = []
    for row in rows:
        measurements = {name: float(row[name]) for name in MEASUREMENT_NAMES if row.get(name) not in (None, "")}
        garments.append(
            GarmentTape(
                garment_id=str(row["garment_id"]),
                measurements=measurements,
                notes=str(row.get("notes") or ""),
            )
        )
    return garments


def load_linesight_json(path: Path | str | None = None) -> list[GarmentLineSight]:
    path = Path(path) if path else DEFAULT_LINESIGHT_JSON
    data = json.loads(path.read_text(encoding="utf-8"))
    garments: list[GarmentLineSight] = []
    for item in data.get("garments") or []:
        garments.append(
            GarmentLineSight(
                garment_id=str(item["garment_id"]),
                measurements={str(k): float(v) for k, v in (item.get("measurements") or {}).items()},
                time_s=float(item["time_s"]) if item.get("time_s") is not None else None,
                defects=dict(item.get("defects") or {}),
                source_status={str(k): str(v) for k, v in (item.get("source_status") or {}).items()},
            )
        )
    return garments


def compare_to_tape(
    tape: list[GarmentTape],
    linesight: list[GarmentLineSight],
    *,
    chart: SizeChart | None = None,
    faulty_id: str = "faulty-demo",
) -> AccuracyReport:
    """Compute mean absolute error (cm) per point and overall."""
    by_id = {g.garment_id: g for g in linesight}
    errors: list[PointError] = []
    times: list[float] = []

    for t in tape:
        if t.garment_id == faulty_id:
            # Faulty demo is for fail-reason checks, not accuracy averages
            continue
        ls = by_id.get(t.garment_id)
        if ls is None:
            continue
        if ls.time_s is not None:
            times.append(ls.time_s)
        for name in MEASUREMENT_NAMES:
            if name not in t.measurements or name not in ls.measurements:
                continue
            tape_cm = t.measurements[name]
            pred_cm = ls.measurements[name]
            errors.append(
                PointError(
                    garment_id=t.garment_id,
                    name=name,
                    tape_cm=tape_cm,
                    linesight_cm=pred_cm,
                    abs_error_cm=abs(pred_cm - tape_cm),
                )
            )

    by_point: dict[str, list[float]] = {name: [] for name in MEASUREMENT_NAMES}
    for err in errors:
        by_point[err.name].append(err.abs_error_cm)

    mean_by_point = {name: (sum(vals) / len(vals) if vals else 0.0) for name, vals in by_point.items()}
    mean_all = (sum(e.abs_error_cm for e in errors) / len(errors)) if errors else 0.0
    mean_time = (sum(times) / len(times)) if times else None

    chart = chart or load_size_chart()
    faulty_report = _evaluate_faulty(tape, by_id, chart, faulty_id=faulty_id)

    n = len({e.garment_id for e in errors})
    message = f"{n} garments: mean abs error {mean_all:.2f} cm" + (
        f"; mean time {mean_time:.1f}s" if mean_time is not None else ""
    )
    return AccuracyReport(
        n_garments=n,
        mean_abs_error_cm=mean_all,
        mean_abs_error_by_point=mean_by_point,
        mean_time_s=mean_time,
        per_garment_errors=errors,
        faulty=faulty_report,
        message=message,
    )


def _evaluate_faulty(
    tape: list[GarmentTape],
    linesight_by_id: dict[str, GarmentLineSight],
    chart: SizeChart,
    *,
    faulty_id: str,
) -> dict[str, Any] | None:
    tape_row = next((t for t in tape if t.garment_id == faulty_id), None)
    ls = linesight_by_id.get(faulty_id)
    if tape_row is None or ls is None:
        return None

    garment = check_garment(
        faulty_id,
        ls.measurements,
        chart,
        source_status=ls.source_status or {n: "ok" for n in ls.measurements},
        defects=ls.defects,
    )
    failed = [m.name for m in garment.measurements if m.status == "fail"]
    stain = any(str(d.get("type", "")).lower() == "stain" for d in (ls.defects.get("defects") or []))
    return {
        "garment_id": faulty_id,
        "notes": tape_row.notes,
        "tape_sleeve_cm": tape_row.measurements.get("sleeve"),
        "linesight_sleeve_cm": ls.measurements.get("sleeve"),
        "spec_status": garment.status,
        "failed_measurements": failed,
        "defect_status": ls.defects.get("status"),
        "stain_detected": stain,
        "fails_for_right_reasons": garment.status == "fail"
        and "sleeve" in failed
        and (ls.defects.get("status") == "fail")
        and stain,
    }


def render_results_markdown(report: AccuracyReport) -> str:
    """Full docs/results.md body (measurement section filled; other modules TBD)."""
    lines = [
        "# Results",
        "",
        "Honest numbers for the demo and judges. Measurement figures below come from",
        "`python backend/scripts/compare_measurement_accuracy.py --write-docs`.",
        "Other modules fill in their sections as accuracy tests land.",
        "",
        "## Final measurement (ArUco + points of measure)",
        "",
        "| Metric | Value |",
        "|---|---:|",
        f"| Garments compared | {report.n_garments} (faulty demo excluded from averages) |",
        f"| **Mean absolute error** | **{report.mean_abs_error_cm:.2f} cm** |",
    ]
    if report.mean_time_s is not None:
        lines.append(f"| Mean time per garment | {report.mean_time_s:.1f} s |")
    lines.extend(["", "| Measurement | Mean abs error (cm) |", "|---|---:|"])
    for name in MEASUREMENT_NAMES:
        lines.append(f"| {name} | {report.mean_abs_error_by_point.get(name, 0.0):.2f} |")

    lines.extend(["", "### Faulty demo sample", "", "| Check | Result |", "|---|---|"])
    if report.faulty:
        f = report.faulty
        failed = ", ".join(f.get("failed_measurements") or []) or "none"
        right = "Yes" if f.get("fails_for_right_reasons") else "No"
        lines.extend(
            [
                f"| Garment | `{f['garment_id']}` — {f.get('notes') or 'deliberately faulty'} |",
                f"| Tape sleeve | {f.get('tape_sleeve_cm')} cm (LineSight {f.get('linesight_sleeve_cm')} cm) |",
                f"| Spec | **{f.get('spec_status')}** on `{failed}` |",
                f"| Defects | **{f.get('defect_status')}**, stain detected={f.get('stain_detected')} |",
                f"| Right reasons? | **{right}** |",
            ]
        )
    else:
        lines.append("| | No `faulty-demo` row found in tape / LineSight samples. |")

    lines.extend(
        [
            "",
            "Sources: `samples/photos/tape.csv`, `samples/photos/linesight_measurements.json`.",
            "Replace the JSON with live `/measurement` runs once mat photos are captured.",
            "See `samples/photos/FAULT_DEMO.md`.",
            "",
            "## Time study",
            "",
            "_Pending stopwatch comparison (issue #5). Placeholder for demo beat._",
            "",
            "| Metric | Value |",
            "|---|---:|",
            "| Mean absolute error (s) | TBD |",
            "| Cycles tested | TBD |",
            "",
            "## Line planning",
            "",
            "_Pending before/after efficiency numbers (issue #3)._",
            "",
            "| Metric | Value |",
            "|---|---:|",
            "| Efficiency before | TBD |",
            "| Efficiency after | TBD |",
            "",
            "## Inline quality",
            "",
            "_Pending planted-defect catch rate (issue #6)._",
            "",
            "| Metric | Value |",
            "|---|---:|",
            "| Planted defect caught | TBD |",
            "",
        ]
    )
    return "\n".join(lines)


def write_results_md(report: AccuracyReport, path: Path | str | None = None) -> Path:
    path = Path(path) if path else DEFAULT_RESULTS_MD
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render_results_markdown(report), encoding="utf-8")
    return path
