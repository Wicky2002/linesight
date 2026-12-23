"""Demo data: one style, two lines, and yesterday's production for workflow testing.

Dates are relative to "today" in Sri Lanka time, so a fresh seed always has data for
yesterday. IDs are fixed, so seeding twice overwrites instead of duplicating.

What yesterday looks like (the workflow dry runs rely on this):
- Line 1: 36 inline inspections, 3 fails -> its defect rate goes above 3% mid-morning.
- Line 2: 36 inline inspections, 1 fail late in the day -> stays under 3%.
- Batch B-102 (Line 1, size L) fails final measurement; B-101 and B-103 pass.
- Collar attach (op-02) on Line 1 is timed at about 34 s a piece against a 44 s standard
  (rushed), and its failed pieces trace back to it: the cause finder's demo.
- Hourly output: Line 1 drops under 80 % of its 60/hour target from 12:00 to 14:00.
- 60 days of history before that (fewer checks a day), for replaying a rule over a month and
  comparing a month with the one before. Its daily output follows two real sewing teams
  (REAL_OUTPUT_VS_TARGET); its inspections and batches are made up.
  Line 1's collar defects spike on some days; final-check pass rates slip over the last
  3 days, which puts order ORD-7781 at risk (the shipment-risk demo).
- A second style, ST-2001, that a line can switch to (the time-study planning demo).
"""

from __future__ import annotations

import random
from datetime import UTC, date, datetime, time, timedelta

from app.db import FACTORY_TZ, Doc, Store
from app.insights import add_working_days
from app.measurement import aql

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
                {"index": 1, "start_s": 0.0, "end_s": 34.0},
                {"index": 2, "start_s": 34.0, "end_s": 69.5},
                {"index": 3, "start_s": 69.5, "end_s": 103.1},
            ],
            "observed_min": 0.5728,
            "rating": 1.10,
            "allowance": 0.15,
            "smv": 0.72,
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
            "target_per_hour": TARGET_PER_HOUR,
            "assignments": [
                {"station": 1, "operation_ids": ["op-01", "op-08"], "workers": 1},
                {"station": 2, "operation_ids": ["op-02"], "workers": 2},
                {"station": 3, "operation_ids": ["op-03"], "workers": 1},  # 1.10 min a piece -> about 54 an hour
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
    # A lot judged by AQL (ISO 2859-1), half way through its sample: the inspector is told how many more to check.
    lot = {"lot_size": 280, "aql_major": "2.5", "aql_minor": "4.0"}
    judged = aql.judge(lot["lot_size"], 14, 1, 1, lot["aql_major"], lot["aql_minor"])
    batches.append(
        {
            "id": "B-104",
            "line_id": "L2",
            "size": "M",
            "style_id": STYLE_ID,
            "date": yday_s,
            "pieces_measured": 14,
            "pieces_passed": 12,
            "pieces_check_by_hand": 0,
            "failed_points": [{"point": "body_length", "spec_cm": 72.0, "tolerance_cm": 1.0, "worst_cm": 74.1}],
            "pass_rate": round(12 / 14, 3),
            "lot": lot,
            "majors": 1,
            "minors": 1,
            "aql": judged.to_dict(),
            "sample_size": judged.sample_size,
            "status": "measuring",
            "ship_decision": "pending",
            "measured_at": _iso(yday, 16, 10),
            "created_at": _iso(yday, 15, 40),
        }
    )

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

    styles.append(
        {
            "id": "ST-2001",
            "name": "Ladies' crew-neck tee",
            "buyer": "Northwind Apparel",
            "merchandiser_id": "u-merch",
            "sizes": ["S", "M"],
            "size_chart": {
                "S": {"chest_width": 46.0, "body_length": 62.0, "sleeve_length": 16.0},
                "M": {"chest_width": 49.0, "body_length": 64.0, "sleeve_length": 17.0},
            },
            "tolerance_cm": 1.0,
            "batch_pass_threshold": 0.9,
            # Judged the way the buyer's QA does: ISO 2859-1 AQL, 2.5 major / 4.0 minor, usual lot 280.
            "inspection": "aql",
            "default_lot_size": 280,
            "aql_major": "2.5",
            "aql_minor": "4.0",
            "golden_sample_image": None,
            "created_at": seeded_at,
        }
    )
    tee_ops = [
        ("op-21", "Shoulder join", "overlock", 0.40),
        ("op-22", "Neck rib attach", "overlock", 0.60),
        ("op-23", "Neck tape", "single needle", 0.45),
        ("op-24", "Sleeve attach", "overlock", 0.85),
        ("op-25", "Side seam", "overlock", 0.65),
        ("op-26", "Sleeve hem", "flatlock", 0.45),
        ("op-27", "Bottom hem", "flatlock", 0.50),
    ]
    operations += [
        {"id": oid, "style_id": "ST-2001", "sequence": i + 1, "name": name, "machine": machine, "smv": smv}
        for i, (oid, name, machine, smv) in enumerate(tee_ops)
    ]

    history = _history(today, batch_threshold=styles[0]["batch_pass_threshold"])
    inspections += history["inspections"]
    batches += history["batches"]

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
        "output_logs": history["output_logs"],
        "orders": _orders(today),
        "workflows": _example_workflows(seeded_at),
    }


# Yesterday's hourly output: Line 1 falls behind after lunch (target 60 an hour).
YESTERDAY_OUTPUT = {
    "L1": [52, 55, 54, 50, 44, 43, 46, 53],
    "L2": [55, 57, 58, 56, 55, 57, 58, 56],
}
# Actual output as a share of the day's target for two real sewing teams, latest working day first.
# Productivity Prediction of Garment Employees (UCI, https://doi.org/10.24432/C51S6D, CC BY 4.0):
# a factory in Bangladesh, January to March 2015, actual_productivity / targeted_productivity.
# Only this daily ratio is real. Our dates, the spread over the hours and the 60 an hour target are not,
# and the dataset has no quality records, so inspections and batches stay made up.
REAL_OUTPUT_VS_TARGET = {
    "L1": [  # team 8: some days far below target
        1.0,
        1.0,
        1.0,
        1.0,
        0.54,
        1.0,
        1.0,
        1.0,
        1.0,
        1.0,
        1.0,
        1.0,
        1.0,
        1.0,
        1.0,
        0.39,
        1.0,
        0.89,
        1.0,
        1.0,
        0.71,
        1.19,
        0.79,
        1.0,
        0.5,
        0.52,
        0.71,
        1.0,
        0.84,
        0.4,
        0.78,
        0.57,
        0.67,
        1.0,
        1.0,
        1.0,
        1.0,
        0.69,
        1.0,
        1.0,
        1.0,
        1.0,
        1.0,
        1.06,
        1.06,
        1.06,
        1.06,
        1.06,
        1.06,
        1.06,
        1.06,
        1.0,
        1.0,
        1.06,
    ],
    "L2": [  # team 11: steadier
        1.0,
        1.0,
        1.0,
        1.0,
        1.0,
        1.0,
        1.0,
        1.0,
        1.0,
        0.85,
        1.0,
        1.0,
        1.0,
        1.0,
        1.0,
        0.9,
        1.0,
        1.17,
        1.0,
        0.81,
        1.0,
        1.0,
        1.0,
        1.45,
        0.94,
        1.0,
        1.0,
        1.0,
        1.0,
        1.0,
        1.0,
        1.0,
        1.0,
        1.0,
        1.0,
        1.0,
        0.74,
        1.0,
        0.79,
        1.0,
        1.0,
        1.0,
        1.0,
        1.0,
        1.0,
        1.0,
        1.0,
        1.0,
        0.83,
        1.0,
        1.0,
        1.35,
        1.0,
        0.52,
    ],
}
REAL_OUTPUT_SOURCE = "uci-garment-productivity"
TARGET_PER_HOUR = 60
HISTORY_DAYS = 60


def _history(today: date, batch_threshold: float) -> dict[str, list[Doc]]:
    """Yesterday's hourly output plus HISTORY_DAYS before it: checks, batches and output (Mon-Sat)."""
    rng = random.Random(1042)  # same history every time
    yday = today - timedelta(days=1)
    output: list[Doc] = []
    for line, counts in YESTERDAY_OUTPUT.items():
        for i, pieces in enumerate(counts):
            output.append(_output(line, yday, 8 + i, pieces))

    inspections: list[Doc] = []
    batches: list[Doc] = []
    collar_spike_days = {3, 9, 17, 24}  # days ago (counting from yesterday) when op-02 makes defects
    worked = 0  # working days back, to walk through the real figures
    for ago in range(1, HISTORY_DAYS + 1):
        day = yday - timedelta(days=ago)
        if day.weekday() == 6:  # Sunday: the factory is closed
            continue
        d = day.isoformat()
        for line in LINES:
            per_hour = TARGET_PER_HOUR * REAL_OUTPUT_VS_TARGET[line][worked]
            for h in range(8, 16):
                pieces = round(per_hour) + rng.randint(-3, 3)
                output.append({**_output(line, day, h, pieces), "source": REAL_OUTPUT_SOURCE})
            for i in range(12):
                minutes = 8 * 60 + 40 * i
                spike = line == "L1" and ago in collar_spike_days and i in (3, 6, 9)
                other = rng.random() < 0.03
                failed = spike or other
                op_id = "op-02" if spike else rng.choice(["op-04", "op-05", "op-07"])
                dtype = "skipped_stitches" if spike else rng.choice(["wrinkled_seam", "loose_threads"])
                inspections.append(
                    {
                        "id": f"in-hist-{line}-{d}-{i:02d}",
                        "style_id": STYLE_ID,
                        "line_id": line,
                        "date": d,
                        "created_at": _iso(day, minutes // 60, minutes % 60),
                        "result": "fail" if failed else "pass",
                        "defects": [
                            {
                                "type": dtype,
                                "description": "Seeded history",
                                "box_2d": [120, 380, 260, 620],
                                "severity": "major",
                                "likely_operation_id": op_id,
                                "confidence": 0.85,
                            }
                        ]
                        if failed
                        else [],
                        "likely_operation_id": op_id if failed else None,
                        "confidence": 0.85 if failed else 0.93,
                        "check_by_hand": False,
                        "inspector_id": "u-qi",
                        "source": "seed",
                    }
                )
            # One batch a line a day. The last few days slip to 9 of 10 (still a pass).
            passed = 9 if ago <= 2 else (10 if rng.random() < 0.85 else 9)
            pass_rate = round(passed / 10, 3)
            batches.append(
                {
                    "id": f"B-H{day.strftime('%m%d')}-{line}",
                    "line_id": line,
                    "style_id": STYLE_ID,
                    "size": "M",
                    "pieces_measured": 10,
                    "pieces_passed": passed,
                    "failed_points": []
                    if passed == 10
                    else [{"point": "sleeve_length", "spec_cm": 22.0, "tolerance_cm": 1.0, "worst_cm": 23.3}],
                    "date": d,
                    "measured_at": _iso(day, 15, 0),
                    "created_at": _iso(day, 15, 0),
                    "pass_rate": pass_rate,
                    "status": "pass" if pass_rate >= batch_threshold else "fail",
                    "ship_decision": "ship" if pass_rate >= batch_threshold else "pending",
                }
            )
        worked += 1
    return {"inspections": inspections, "batches": batches, "output_logs": output}


def _output(line: str, day: date, hour: int, pieces: int) -> Doc:
    return {
        "id": f"out-{line}-{day.isoformat()}-{hour:02d}",
        "line_id": line,
        "style_id": STYLE_ID,
        "date": day.isoformat(),
        "hour": hour,
        "pieces": pieces,
        "by": f"u-sup-{line.lower()}",
        "created_at": _iso(day, hour, 59),
        "updated_at": _iso(day, hour, 59),
    }


def _orders(today: date) -> list[Doc]:
    """ORD-7781 makes its date at last month's pass rate, but not at the last 3 days' rate."""
    return [
        {
            "id": "ORD-7781",
            "style_id": STYLE_ID,
            "buyer": "Northwind Apparel",
            "quantity": ORDER_7781_QUANTITY,
            "due_date": add_working_days(today, ORDER_7781_DUE_IN).isoformat(),
            "start_date": (today - timedelta(days=14)).isoformat(),
            "line_ids": ["L1", "L2"],
            "good_pieces_before": ORDER_7781_BEFORE,
            "status": "open",
        },
        {
            "id": "ORD-7802",
            "style_id": STYLE_ID,
            "buyer": "Harbor & Co",
            "quantity": 4_000,
            "due_date": (today + timedelta(days=30)).isoformat(),
            "start_date": (today - timedelta(days=3)).isoformat(),
            "line_ids": ["L2"],
            "good_pieces_before": 0,
            "status": "open",
        },
    ]


# Tuned so the order is on track at last month's pass rate but late at the last 3 days' rate.
ORDER_7781_QUANTITY = 40_000
ORDER_7781_DUE_IN = 34  # working days
ORDER_7781_BEFORE = 0


def load_into(store: Store, today: date | None = None) -> dict[str, int]:
    """Write the seed into a store. Returns documents written per collection."""
    counts: dict[str, int] = {}
    for collection, docs in build(today).items():
        for doc in docs:
            store.set(collection, doc["id"], doc)
        counts[collection] = len(docs)
    return counts


# The four cross-module workflows, as drafts: a manager can test, replay and turn them on
# without a Gemini key.
EXAMPLE_WORKFLOWS = {
    "wf-example-why": (
        "When a piece fails inline inspection, find out why and tell the supervisor",
        {
            "name": "Explain failed pieces",
            "description": "Each failed piece: find which step causes it and why, and tell the supervisor.",
            "trigger": {"type": "event", "event": "inspection.completed"},
            "actions": [{"tool": "find_cause", "to_role": "supervisor"}],
        },
    ),
    "wf-example-rebalance": (
        "If a line stays under 80% of target for 2 hours, draft a new line plan for me to approve",
        {
            "name": "Re-plan a line that falls behind",
            "description": "Under 80% of target for 2 hours: draft a line plan with measured SMVs for approval.",
            "trigger": {"type": "event", "event": "output.logged"},
            "conditions": [{"metric": "output_vs_target", "op": "<", "value": 80, "hours": 2}],
            "actions": [{"tool": "rebalance_line"}],
            "needs_approval": True,
        },
    ),
    "wf-example-shipments": (
        "Every morning at 7:30, warn the merchandiser about orders that will miss their date",
        {
            "name": "Shipment risk",
            "description": "Each morning: forecast open orders and warn the merchandiser about late ones.",
            "trigger": {"type": "schedule", "time": "07:30"},
            "actions": [{"tool": "check_shipments", "to_role": "merchandiser", "channel": "email"}],
        },
    ),
    "wf-example-studies": (
        "When a line starts a new style, schedule a time study of each step within 2 days",
        {
            "name": "Time-study new styles",
            "description": "New style on a line: a time study task for each step, due in 2 working days.",
            "trigger": {"type": "event", "event": "style.started"},
            "actions": [{"tool": "schedule_time_studies", "to_role": "engineer", "days": 2}],
        },
    ),
}


def _example_workflows(seeded_at: str) -> list[Doc]:
    from app.workflows.builder import summarize
    from app.workflows.schema import Workflow

    docs = []
    for wid, (request, spec) in EXAMPLE_WORKFLOWS.items():
        wf = Workflow.model_validate(spec)
        docs.append(
            {
                "id": wid,
                "request": request,
                "workflow": wf.model_dump(),
                "summary": summarize(wf),
                "warnings": [],
                "status": "draft",
                "created_by": "u-manager",
                "created_at": seeded_at,
                "updated_at": seeded_at,
                "source": "seed",
            }
        )
    return docs
