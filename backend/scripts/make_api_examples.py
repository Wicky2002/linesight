"""Write docs/api-examples/{time-study,line-plan,style-operations}.json from the real endpoints.

Run from the repo root after changing a time-study or line-planning response:
    python backend/scripts/make_api_examples.py

Runs the API in-process on the seeded memory store, signed in through AUTH_MODE=dev. Gemini
is replaced by a fixed timing (8 cycles of label attach, cycle 3 slow) so the output is the
same every time; ids and timestamps are fixed too. The frontend falls back to these files
when the backend is not running.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
# Fixed settings, whatever the local .env says, so every machine writes the same files.
os.environ.update(DB_BACKEND="memory", AUTH_MODE="dev", GEMINI_API_KEY="", MIN_CONFIDENCE="0.6", TIME_STUDY_FPS="2")

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402
from app.routers import time_study as time_study_router  # noqa: E402
from app.time_study.gemini import VideoTiming, parse_timing  # noqa: E402

OUT = ROOT / "docs" / "api-examples"
FIXED = {"created_at": "2026-12-09T04:30:00+00:00", "date": "2026-12-09"}

# Label attach: (pick up, position label, sew, aside) seconds per cycle. Cycle 3 is re-positioned.
CYCLES = [
    (3.0, 3.8, 6.9, 1.5),
    (3.2, 4.0, 7.1, 1.6),
    (4.5, 5.6, 10.1, 2.2),
    (3.0, 3.8, 6.7, 1.5),
    (3.1, 3.9, 7.0, 1.6),
    (3.2, 4.0, 7.3, 1.6),
    (3.1, 3.9, 6.9, 1.5),
    (3.2, 4.0, 7.0, 1.6),
]


def fixed_timing(path: Path, *, operation: str | None = None, fps: float | None = None) -> VideoTiming:
    cycles, t = [], 1.5
    for index, seconds in enumerate(CYCLES, start=1):
        start, elements = t, []
        for name, duration in zip(("Pick up", "Align", "Sew", "Aside"), seconds, strict=True):
            elements.append({"name": name, "start_s": round(t, 1), "end_s": round(t + duration, 1)})
            t += duration
        cycles.append(
            {
                "index": index,
                "start_s": round(start, 1),
                "end_s": round(t, 1),
                "complete": True,
                "work_elements": elements,
            }
        )
    video_seconds = round(t + 1.6, 1)
    parsed = parse_timing(
        {
            "cycles": cycles,
            "confidence": 0.86,
            "notes": "8 complete cycles. In cycle 3 the operator re-positioned the label twice.",
        },
        video_seconds=video_seconds,
    )
    fields = {name: getattr(parsed, name) for name in parsed.__dataclass_fields__}
    return VideoTiming(
        **fields,
        model="gemini-3.5-flash-lite",
        fps=fps or 2.0,
        video_seconds=video_seconds,
        elapsed_s=18.4,
        video_deleted=True,
    )


def write(name: str, data) -> None:
    path = OUT / name
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    print(f"wrote {path.relative_to(ROOT)}")


def main() -> int:
    time_study_router.analyze_video = fixed_timing
    OUT.mkdir(parents=True, exist_ok=True)
    engineer = TestClient(app, headers={"X-Dev-User": "u-eng"})

    operations = engineer.get("/styles/ST-1042/operations")
    operations.raise_for_status()
    write("style-operations.json", [{**o, **{"created_at": FIXED["created_at"]}} for o in operations.json()])

    study = engineer.post(
        "/time-study",
        data={"style_id": "ST-1042", "operation_id": "op-08", "line_id": "L1", "fps": "2", "rating": "1.0"},
        files={"video": ("label-attach.mp4", b"\x00" * 1024, "video/mp4")},
    )
    study.raise_for_status()
    write("time-study.json", {**study.json(), "id": "ts_demo_001", "by": "u-eng", **FIXED})

    plan = engineer.post(
        "/line-plan",
        json={
            "style_id": "ST-1042",
            "line_id": "L1",
            "workers": 6,
            "target_per_hour": 60,
            "operations": [{"id": o["id"], "smv": o["smv"]} for o in operations.json()],
        },
    )
    plan.raise_for_status()
    write("line-plan.json", {**plan.json(), "id": "lp_demo_001", "by": "u-eng", **FIXED})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
