"""Size-chart spec check and batch ship/hold recommendation."""

from __future__ import annotations

import csv
import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Literal

from app.measurement.points import MEASUREMENT_NAMES

SpecStatus = Literal["pass", "fail", "check_by_hand"]
Recommendation = Literal["ship", "hold"]

DEFAULT_SHIP_THRESHOLD = 0.8
REPO_SAMPLES = Path(__file__).resolve().parents[3] / "samples" / "charts"
DEFAULT_CHART_PATH = REPO_SAMPLES / "st-1042-m.json"


@dataclass(frozen=True)
class MeasurementSpec:
    target: float
    tolerance: float

    def contains(self, value_cm: float) -> bool:
        return abs(value_cm - self.target) <= self.tolerance


@dataclass(frozen=True)
class SizeChart:
    style_id: str
    size: str
    measurements: dict[str, MeasurementSpec]
    unit: str = "cm"
    name: str = ""
    ship_pass_rate_threshold: float = DEFAULT_SHIP_THRESHOLD

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SizeChart:
        specs = {
            name: MeasurementSpec(target=float(spec["target"]), tolerance=float(spec["tolerance"]))
            for name, spec in (data.get("measurements") or {}).items()
        }
        return cls(
            style_id=str(data["style_id"]),
            size=str(data.get("size", "")),
            measurements=specs,
            unit=str(data.get("unit", "cm")),
            name=str(data.get("name", "")),
            ship_pass_rate_threshold=float(data.get("ship_pass_rate_threshold", DEFAULT_SHIP_THRESHOLD)),
        )

    @classmethod
    def from_style(cls, style: dict[str, Any], size: str) -> SizeChart:
        """The chart for one size of a `styles` document (size_chart, tolerance_cm, batch_pass_threshold)."""
        chart = (style.get("size_chart") or {}).get(size)
        if not chart:
            raise KeyError(f"Style {style.get('id')} has no size chart for size {size!r}")
        default_tol = float(style.get("tolerance_cm", 1.0))
        tolerances = style.get("tolerances_cm") or {}  # optional per-point tolerances
        specs = {
            name: MeasurementSpec(target=float(target), tolerance=float(tolerances.get(name, default_tol)))
            for name, target in chart.items()
        }
        return cls(
            style_id=str(style["id"]),
            size=size,
            measurements=specs,
            name=str(style.get("name", "")),
            ship_pass_rate_threshold=float(style.get("batch_pass_threshold", DEFAULT_SHIP_THRESHOLD)),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "style_id": self.style_id,
            "size": self.size,
            "unit": self.unit,
            "name": self.name,
            "ship_pass_rate_threshold": self.ship_pass_rate_threshold,
            "measurements": {
                name: {"target": spec.target, "tolerance": spec.tolerance} for name, spec in self.measurements.items()
            },
        }


def load_size_chart(path: Path | str | None = None) -> SizeChart:
    path = Path(path) if path else DEFAULT_CHART_PATH
    if path.suffix.lower() == ".csv":
        return _load_chart_csv(path)
    data = json.loads(path.read_text(encoding="utf-8"))
    return SizeChart.from_dict(data)


def _load_chart_csv(path: Path) -> SizeChart:
    """CSV columns: style_id,size,measurement,target,tolerance[,ship_pass_rate_threshold]."""
    with path.open(newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    if not rows:
        raise ValueError(f"Empty size chart CSV: {path}")
    first = rows[0]
    specs = {
        row["measurement"]: MeasurementSpec(target=float(row["target"]), tolerance=float(row["tolerance"]))
        for row in rows
    }
    threshold = float(first.get("ship_pass_rate_threshold") or DEFAULT_SHIP_THRESHOLD)
    return SizeChart(
        style_id=str(first["style_id"]),
        size=str(first.get("size", "")),
        measurements=specs,
        ship_pass_rate_threshold=threshold,
        name=path.stem,
    )


@dataclass
class MeasurementCheck:
    name: str
    actual_cm: float | None
    target_cm: float | None
    tolerance_cm: float | None
    delta_cm: float | None
    status: SpecStatus


@dataclass
class GarmentCheck:
    garment_id: str
    status: SpecStatus
    measurements: list[MeasurementCheck]
    defects: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "garment_id": self.garment_id,
            "status": self.status,
            "measurements": [asdict(m) for m in self.measurements],
            "defects": self.defects,
        }


@dataclass
class BatchCheck:
    batch_id: str
    style_id: str
    size: str
    garments: list[GarmentCheck]
    pass_rate: float
    failures_by_measurement: dict[str, int]
    ship_pass_rate_threshold: float
    recommendation: Recommendation
    message: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "batch_id": self.batch_id,
            "style_id": self.style_id,
            "size": self.size,
            "garments": [g.to_dict() for g in self.garments],
            "pass_rate": self.pass_rate,
            "failures_by_measurement": self.failures_by_measurement,
            "ship_pass_rate_threshold": self.ship_pass_rate_threshold,
            "recommendation": self.recommendation,
            "message": self.message,
        }


def check_measurement(
    name: str,
    actual_cm: float | None,
    chart: SizeChart,
    *,
    source_status: str = "ok",
) -> MeasurementCheck:
    """Compare one measured length to the size chart."""
    spec = chart.measurements.get(name)
    if source_status != "ok" or actual_cm is None or spec is None:
        return MeasurementCheck(
            name=name,
            actual_cm=actual_cm,
            target_cm=spec.target if spec else None,
            tolerance_cm=spec.tolerance if spec else None,
            delta_cm=None,
            status="check_by_hand",
        )

    delta = actual_cm - spec.target
    status: SpecStatus = "pass" if spec.contains(actual_cm) else "fail"
    return MeasurementCheck(
        name=name,
        actual_cm=actual_cm,
        target_cm=spec.target,
        tolerance_cm=spec.tolerance,
        delta_cm=delta,
        status=status,
    )


def check_garment(
    garment_id: str,
    measured: dict[str, float | None],
    chart: SizeChart,
    *,
    source_status: dict[str, str] | None = None,
    defects: dict[str, Any] | None = None,
) -> GarmentCheck:
    """Pass / fail / check_by_hand for one garment against the chart."""
    source_status = source_status or {}
    names = list(chart.measurements.keys()) or list(MEASUREMENT_NAMES)
    checks = [
        check_measurement(
            name,
            measured.get(name),
            chart,
            source_status=source_status.get(name, "ok" if name in measured else "check_by_hand"),
        )
        for name in names
    ]

    defect_info = defects or {}
    defect_fail = defect_info.get("status") == "fail"

    if any(c.status == "fail" for c in checks) or defect_fail:
        status: SpecStatus = "fail"
    elif any(c.status == "check_by_hand" for c in checks) or defect_info.get("status") == "check_by_hand":
        status = "check_by_hand"
    else:
        status = "pass"

    return GarmentCheck(garment_id=garment_id, status=status, measurements=checks, defects=defect_info)


def check_batch(
    batch_id: str,
    garments: list[GarmentCheck],
    chart: SizeChart,
    *,
    ship_pass_rate_threshold: float | None = None,
) -> BatchCheck:
    """Aggregate garment results into pass rate + ship/hold."""
    threshold = chart.ship_pass_rate_threshold if ship_pass_rate_threshold is None else ship_pass_rate_threshold
    total = len(garments)
    passed = sum(1 for g in garments if g.status == "pass")
    pass_rate = (passed / total) if total else 0.0

    failures: dict[str, int] = {name: 0 for name in chart.measurements}
    for garment in garments:
        for m in garment.measurements:
            if m.status == "fail":
                failures[m.name] = failures.get(m.name, 0) + 1

    # Hold if pass rate is below threshold, or any garment still needs a hand check
    needs_hand = any(g.status == "check_by_hand" for g in garments)
    recommendation: Recommendation = "ship" if pass_rate >= threshold and not needs_hand else "hold"
    message = f"{passed}/{total} garments passed ({pass_rate:.0%}); recommendation={recommendation}"
    return BatchCheck(
        batch_id=batch_id,
        style_id=chart.style_id,
        size=chart.size,
        garments=garments,
        pass_rate=pass_rate,
        failures_by_measurement=failures,
        ship_pass_rate_threshold=threshold,
        recommendation=recommendation,
        message=message,
    )
