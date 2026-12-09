"""Demo data: one style, two lines, and yesterday's production for workflow testing.

Dates are relative to "today" in Sri Lanka time, so a fresh seed always has data for
yesterday. IDs are fixed, so seeding twice overwrites instead of duplicating.

What yesterday looks like (the workflow dry runs rely on this):
- Line 1: 36 inline inspections, 3 fails -> its defect rate goes above 3% mid-morning.
- Line 2: 36 inline inspections, 1 fail late in the day -> stays under 3%.
- Batch B-102 (Line 1, size L) fails final measurement; B-101 and B-103 pass.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta

from app.db import FACTORY_TZ, Doc, Store

STYLE_ID = "ST-1042"
LINES = ("L1", "L2")


def _iso(day: date, hh: int, mm: int) -> str:
    local = datetime.combine(day, time(hh, mm), tzinfo=FACTORY_TZ)
    return local.astimezone(UTC).isoformat(timespec="seconds")


def build(today: date | None = None) -> dict[str, list[Doc]]:
    today = today or datetime.now(FACTORY_TZ).date()
    yday = today - timedelta(days=1)
    yday_s = yday.isoformat()
    seeded_at = _iso(yday, 7, 0)

    users = [
        {"id": "u-manager", "name": "Nadeesha Perera", "role": "manager", "line_id": None},
        {"id": "u-sup-l1", "name": "Kasun Silva", "role": "supervisor", "line_id": "L1"},
        {"id": "u-sup-l2", "name": "Dilani Fernando", "role": "supervisor", "line_id": "L2"},
        {"id": "u-qi", "name": "Ruwan Jayasinghe", "role": "inspector", "line_id": None},
        {"id": "u-eng", "name": "Tharindu Rajapaksha", "role": "engineer", "line_id": None},
        {"id": "u-admin", "name": "LineSight Admin", "role": "admin", "line_id": None},
        {"id": "u-merch", "name": "Ishara Bandara", "role": "merchandiser", "line_id": None},
        {"id": "u-maint", "name": "Chamara Weerasinghe", "role": "maintenance", "line_id": None},
    ]
    for u in users:
        u["email"] = f"{u['id']}@example.com"
        u["created_at"] = seeded_at

    lines = [
        {"id": "L1", "name": "Line 1", "supervisor_id": "u-sup-l1", "workers": 12, "current_style_id": STYLE_ID},
        {"id": "L2", "name": "Line 2", "supervisor_id": "u-sup-l2", "workers": 12, "current_style_id": STYLE_ID},
    ]

    styles = [
        {
            "id": STYLE_ID,
            "name": "Men's pique polo",
            "buyer": "Northwind Apparel",
            "merchandiser_id": "u-merch",
            "sizes": ["M", "L"],
            # Buyer's size chart, centimetres, measured flat.
            "size_chart": {
                "M": {"chest_width": 54.0, "body_length": 72.0, "sleeve_length": 22.0},
                "L": {"chest_width": 57.0, "body_length": 74.0, "sleeve_length": 23.0},
            },
            "tolerance_cm": 1.0,
            "batch_pass_threshold": 0.9,
            "golden_sample_image": None,
            "created_at": seeded_at,
        }
    ]

    ops = [
        ("op-01", "Shoulder join", "overlock", 0.45),
        ("op-02", "Collar attach", "single needle", 0.85),
        ("op-03", "Placket set", "single needle", 1.10),
        ("op-04", "Sleeve attach", "overlock", 0.95),
        ("op-05", "Side seam", "overlock", 0.70),
        ("op-06", "Sleeve hem", "flatlock", 0.50),
        ("op-07", "Bottom hem", "flatlock", 0.55),
        ("op-08", "Label attach", "single needle", 0.30),
    ]
    operations = [
        {"id": oid, "style_id": STYLE_ID, "sequence": i + 1, "name": name, "machine": machine, "smv": smv}
        for i, (oid, name, machine, smv) in enumerate(ops)
    ]

    time_studies = [
        {
            "id": "ts-seed-1",
            "style_id": STYLE_ID,
            "operation_id": "op-02",
            "line_id": "L1",
            "date": yday_s,
            "created_at": _iso(yday, 9, 30),
            "fps": 2,
            "cycles": [
                {"index": 1, "start_s": 0.0, "end_s": 43.5},
                {"index": 2, "start_s": 43.5, "end_s": 86.0},
                {"index": 3, "start_s": 86.0, "end_s": 130.2},
            ],
            "observed_min": 0.72,
            "rating": 1.10,
            "allowance": 0.15,
            "smv": 0.91,
            "flags": [],
            "check_by_hand": False,
            "video_deleted": True,
        }
    ]

    line_plans = [
        {
            "id": f"lp-seed-{line}",
            "style_id": STYLE_ID,
            "line_id": line,
            "date": yday_s,
            "created_at": seeded_at,
            "target_per_hour": 60,
            "assignments": [
                {"station": 1, "operation_ids": ["op-01", "op-08"], "workers": 1},
                {"station": 2, "operation_ids": ["op-02"], "workers": 2},
                {"station": 3, "operation_ids": ["op-03"], "workers": 2},
                {"station": 4, "operation_ids": ["op-04"], "workers": 2},
                {"station": 5, "operation_ids": ["op-05"], "workers": 2},
                {"station": 6, "operation_ids": ["op-06", "op-07"], "workers": 2},
            ],
            "bottleneck_operation_id": "op-03",
            "pieces_per_hour": 54,
            "explanation": "Placket set is the slowest step, so it limits the line to about 54 pieces an hour.",
            "status": "approved",
        }
        for line in LINES
    ]

    # Inline inspections every 15 minutes from 08:00. Planted fails by index.
    fails = {
        "L1": {
            10: ("skipped_stitches", "op-02", "Skipped stitches along the collar seam"),
            22: ("wrinkled_seam", "op-05", "Puckering on the left side seam"),
            30: ("skipped_stitches", "op-02", "Skipped stitches near the collar point"),
        },
        "L2": {34: ("wrinkled_seam", "op-04", "Puckered sleeve seam at the armhole")},
    }
    inspections: list[Doc] = []
    for line in LINES:
        for i in range(36):
            minutes = 8 * 60 + 15 * i
            failed = fails[line].get(i)
            defects = []
            if failed:
                dtype, op_id, desc = failed
                defects.append(
                    {
                        "type": dtype,
                        "description": desc,
                        "box_2d": [120, 380, 260, 620],
                        "severity": "major",
                        "likely_operation_id": op_id,
                        "confidence": 0.86,
                    }
                )
            inspections.append(
                {
                    "id": f"in-seed-{line}-{i:02d}",
                    "style_id": STYLE_ID,
                    "line_id": line,
                    "date": yday_s,
                    "created_at": _iso(yday, minutes // 60, minutes % 60),
                    "result": "fail" if failed else "pass",
                    "defects": defects,
                    "likely_operation_id": failed[1] if failed else None,
                    "confidence": 0.86 if failed else 0.93,
                    "check_by_hand": False,
                    "inspector_id": "u-qi",
                    "source": "seed",
                }
            )

    batches = [
        {
            "id": "B-101",
            "line_id": "L1",
            "size": "M",
            "pieces_measured": 10,
            "pieces_passed": 10,
            "failed_points": [],
            "measured_at": _iso(yday, 11, 0),
        },
        {
            "id": "B-102",
            "line_id": "L1",
            "size": "L",
            "pieces_measured": 10,
            "pieces_passed": 8,
            "failed_points": [{"point": "chest_width", "spec_cm": 57.0, "tolerance_cm": 1.0, "worst_cm": 58.6}],
            "measured_at": _iso(yday, 15, 30),
        },
        {
            "id": "B-103",
            "line_id": "L2",
            "size": "M",
            "pieces_measured": 10,
            "pieces_passed": 10,
            "failed_points": [],
            "measured_at": _iso(yday, 14, 0),
        },
    ]
    for b in batches:
        b["style_id"] = STYLE_ID
        b["date"] = yday_s
        b["created_at"] = b["measured_at"]
        b["pass_rate"] = round(b["pieces_passed"] / b["pieces_measured"], 3)
        b["status"] = "pass" if b["pass_rate"] >= styles[0]["batch_pass_threshold"] else "fail"
        b["ship_decision"] = "ship" if b["status"] == "pass" else "pending"

    approvals = [
        {
            "id": "ap-seed-1",
            "kind": "hold_batch",
            "target": "B-102",
            "summary": "Hold batch B-102: 2 of 10 pieces over chest width tolerance.",
            "requested_by": "agent:coordinator",
            "workflow_run_id": None,
            "status": "pending",
            "decided_by": None,
            "decided_at": None,
            "created_at": _iso(yday, 15, 31),
        }
    ]

    return {
        "users": users,
        "lines": lines,
        "styles": styles,
        "operations": operations,
        "time_studies": time_studies,
        "line_plans": line_plans,
        "inspections": inspections,
        "batches": batches,
        "approvals": approvals,
    }


def load_into(store: Store, today: date | None = None) -> dict[str, int]:
    """Write the seed into a store. Returns documents written per collection."""
    counts: dict[str, int] = {}
    for collection, docs in build(today).items():
        for doc in docs:
            store.set(collection, doc["id"], doc)
        counts[collection] = len(docs)
    return counts
