"""Endpoints for time study and line planning (#4). Gemini is faked; the store is the seeded memory store."""

from pathlib import Path

import pytest

from app.routers import time_study as time_study_router
from app.time_study.gemini import VideoTiming, parse_timing
from tests.conftest import bearer

ENGINEER = bearer("engineer")
INSPECTOR = bearer("inspector")

# Label attach, 8 cycles; cycle 3 is slow.
DURATIONS = [15.2, 15.9, 22.4, 15.0, 15.6, 16.1, 15.4, 15.8]


def fake_timing(durations=DURATIONS, confidence=0.86, fps=2.0) -> VideoTiming:
    cycles, t = [], 1.5
    for i, seconds in enumerate(durations, start=1):
        cycles.append(
            {
                "index": i,
                "start_s": t,
                "end_s": t + seconds,
                "complete": True,
                "work_elements": [
                    {"name": "Pick up", "start_s": t, "end_s": t + 3},
                    {"name": "Sew", "start_s": t + 3, "end_s": t + seconds},
                ],
            }
        )
        t += seconds
    parsed = parse_timing(
        {"cycles": cycles, "confidence": confidence, "notes": "Cycle 3 is slow."},
        video_seconds=t + 1,
        min_confidence=0.6,
    )
    return VideoTiming(
        **vars(parsed), model="gemini-test", fps=fps, video_seconds=t + 1, elapsed_s=12.3, video_deleted=True
    )


@pytest.fixture
def gemini(monkeypatch):
    """Replace the Gemini call; records what it was given and whether the temp video existed."""
    calls = []

    def fake(path: Path, *, operation=None, fps=None):
        calls.append({"path": path, "existed": path.exists(), "operation": operation, "fps": fps})
        return calls_result[0]

    calls_result = [fake_timing()]
    monkeypatch.setattr(time_study_router, "analyze_video", fake)
    fake.calls = calls
    fake.result = calls_result
    return fake


def post_study(client, headers=ENGINEER, video=("clip.mp4", b"\x00" * 2048, "video/mp4"), **form):
    data = {"style_id": "ST-1042", "operation_id": "op-08", "line_id": "L1", "rating": "1.0", "allowance": "0.15"}
    data.update(form)
    return client.post("/time-study", data=data, files={"video": video}, headers=headers)


# --- POST /time-study --------------------------------------------------------------------------


def test_time_study_returns_cycles_smv_and_flags(client, store, gemini) -> None:
    r = post_study(client, fps="5", rating="1.1")
    assert r.status_code == 200, r.text
    body = r.json()

    assert body["id"].startswith("ts_")
    assert (body["style_id"], body["operation_id"], body["operation"], body["line_id"]) == (
        "ST-1042",
        "op-08",
        "Label attach",
        "L1",
    )
    assert len(body["cycles"]) == 8
    cycle3 = body["cycles"][2]
    assert (cycle3["duration_s"], cycle3["flag"], cycle3["excluded"]) == (22.4, "slow", False)
    assert cycle3["flag_reason"].startswith("Cycle 3 is 43% slower")
    assert cycle3["elements"][0] == {"name": "Pick up", "start_s": 32.6, "end_s": 35.6, "duration_s": 3.0}
    assert body["median_cycle_s"] == 15.7
    assert body["observed_min"] == 0.2737
    assert (body["rating"], body["allowance"], body["smv"]) == (1.1, 0.15, 0.35)
    assert body["flags"] == [cycle3["flag_reason"]]
    assert (body["check_by_hand"], body["confidence"], body["model"]) == (False, 0.86, "gemini-test")
    assert body["video_deleted"] is True

    # The upload went to Gemini as a temp file, which is gone now; only timings are stored.
    (call,) = gemini.calls
    assert call["existed"] and not call["path"].exists()
    assert (call["operation"], call["fps"]) == ("Label attach", 5.0)
    assert store.get("time_studies", body["id"]) == body
    (entry,) = store.query("audit_log", where=[("target", "==", body["id"])])
    assert (entry["action"], entry["actor"], entry["model"]) == ("time_study.analyzed", "ai:time_study", "gemini-test")


def test_fps_defaults_to_the_setting(client, gemini) -> None:
    assert post_study(client).status_code == 200
    assert gemini.calls[0]["fps"] is None  # analyze_video falls back to TIME_STUDY_FPS


def test_low_confidence_or_no_cycles_needs_a_person(client, gemini) -> None:
    gemini.result[0] = fake_timing(confidence=0.3)
    body = post_study(client).json()
    assert body["check_by_hand"] is True
    assert body["reasons"] == ["Gemini's confidence is low (30%)"]

    gemini.result[0] = fake_timing(durations=[])
    body = post_study(client).json()
    assert (body["smv"], body["check_by_hand"]) == (None, True)
    assert body["reasons"] == ["No complete cycles were found", "No cycles to work out the SMV from"]


def test_gemini_failure_is_a_503_and_the_temp_video_is_removed(client, monkeypatch) -> None:
    seen = []

    def broken(path, **kwargs):
        seen.append(path)
        raise time_study_router.TimeStudyError("Gemini call failed: quota")

    monkeypatch.setattr(time_study_router, "analyze_video", broken)
    r = post_study(client)
    assert r.status_code == 503
    assert r.json()["detail"]["message"] == "Gemini call failed: quota"
    assert not seen[0].exists()


@pytest.mark.parametrize(
    ("kwargs", "status", "message"),
    [
        ({"video": ("a.txt", b"hello", "text/plain")}, 415, "MP4, MOV"),
        ({"video": ("a.mp4", b"", "video/mp4")}, 400, "empty"),
        ({"operation_id": "op-99"}, 404, "Operation op-99 of style ST-1042 not found"),
        ({"style_id": "ST-9"}, 404, "Operation op-08 of style ST-9 not found"),
        ({"line_id": "L9"}, 404, "Line L9 not found"),
    ],
)
def test_bad_uploads_are_explained(client, gemini, kwargs, status, message) -> None:
    r = post_study(client, **kwargs)
    assert r.status_code == status
    assert message in r.json()["detail"]["message"]
    assert gemini.calls == []


@pytest.mark.parametrize("field", [{"fps": "0"}, {"fps": "11"}, {"rating": "3"}, {"allowance": "-0.1"}])
def test_impossible_settings_are_422(client, gemini, field) -> None:
    assert post_study(client, **field).status_code == 422


def test_oversized_video_is_413(client, gemini, monkeypatch) -> None:
    monkeypatch.setattr(time_study_router, "MAX_VIDEO_BYTES", 1000)
    r = post_study(client)
    assert r.status_code == 413
    assert gemini.calls == []


def test_oversized_upload_is_refused_before_it_is_read(client, gemini, monkeypatch) -> None:
    monkeypatch.setattr(time_study_router, "MAX_VIDEO_BYTES", 10)
    monkeypatch.setattr(time_study_router, "FORM_OVERHEAD_BYTES", 10)
    r = client.post("/time-study", content=b"x" * 100, headers={**ENGINEER, "Content-Type": "multipart/form-data"})
    assert r.status_code == 413
    assert r.json()["detail"]["message"].startswith("The video is over")


def test_undeleted_video_and_bad_cycles_go_to_a_person(client, gemini, monkeypatch) -> None:
    import dataclasses

    gemini.result[0] = dataclasses.replace(fake_timing(), video_deleted=False)
    body = post_study(client).json()
    assert (body["video_deleted"], body["check_by_hand"]) == (False, True)
    assert "Gemini could not delete the video" in body["reasons"][0]

    def bad(*args, **kwargs):
        raise ValueError("Cycle durations must be greater than 0 seconds (cycles [2])")

    gemini.result[0] = fake_timing()
    monkeypatch.setattr(time_study_router, "compute_smv", bad)
    body = post_study(client).json()  # saved for a person to check, not a 500
    assert (body["smv"], body["check_by_hand"]) == (None, True)


def test_only_engineers_run_a_time_study(anon, client, gemini) -> None:
    assert post_study(anon, headers={}).status_code == 401
    assert post_study(client, headers=INSPECTOR).status_code == 403
    assert post_study(client, headers=bearer("admin")).status_code == 200


# --- GET / PATCH /time-study/{id} ---------------------------------------------------------------


def test_excluding_a_cycle_recomputes_without_gemini(client, store, gemini) -> None:
    study = post_study(client).json()

    r = client.patch(f"/time-study/{study['id']}", json={"excluded_cycles": [3]}, headers=ENGINEER)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["smv"] == 0.30 < study["smv"]
    assert body["excluded_cycles"] == [3]
    assert [c["index"] for c in body["cycles"] if c["excluded"]] == [3]
    assert body["cycles"][2]["flag"] == "slow"  # still visible
    assert len(gemini.calls) == 1
    assert client.get(f"/time-study/{study['id']}", headers=INSPECTOR).json() == body

    r = client.patch(f"/time-study/{study['id']}", json={"rating": 1.2}, headers=ENGINEER)
    assert (r.json()["rating"], r.json()["excluded_cycles"]) == (1.2, [3])  # exclusions kept

    actions = [e["action"] for e in store.query("audit_log", where=[("target", "==", study["id"])])]
    assert sorted(actions) == ["time_study.analyzed", "time_study.updated", "time_study.updated"]


def test_patch_works_on_the_seeded_study(client) -> None:
    r = client.patch("/time-study/ts-seed-1", json={"allowance": 0.2}, headers=ENGINEER)
    assert r.status_code == 200, r.text
    assert r.json()["smv"] == 0.76  # 34.4 s mean × 1.10 × 1.20


@pytest.mark.parametrize(
    ("body", "status", "message"),
    [
        ({"excluded_cycles": [9]}, 422, "no cycle [9]"),
        ({"excluded_cycles": [1, 2, 3]}, 422, "at least one cycle"),
        ({"rating": 0}, 422, None),
    ],
)
def test_bad_updates_are_rejected(client, body, status, message) -> None:
    r = client.patch("/time-study/ts-seed-1", json=body, headers=ENGINEER)
    assert r.status_code == status
    if message:
        assert message in r.json()["detail"]["message"]


def test_unknown_study_is_404(client) -> None:
    assert client.get("/time-study/ts_nope", headers=ENGINEER).status_code == 404
    assert client.patch("/time-study/ts_nope", json={}, headers=ENGINEER).status_code == 404


# --- line planning ------------------------------------------------------------------------------

SEED_OPS = [
    {"id": "op-01", "smv": 0.45},
    {"id": "op-02", "smv": 0.85},
    {"id": "op-03", "smv": 1.10},
    {"id": "op-04", "smv": 0.95},
    {"id": "op-05", "smv": 0.70},
    {"id": "op-06", "smv": 0.50},
    {"id": "op-07", "smv": 0.55},
    {"id": "op-08", "smv": 0.30},
]


def plan_request(**overrides) -> dict:
    return {"style_id": "ST-1042", "line_id": "L1", "workers": 6, "operations": SEED_OPS} | overrides


def test_line_plan_returns_before_after_and_explanation(client, store) -> None:
    r = client.post("/line-plan", json=plan_request(target_per_hour=60), headers=ENGINEER)
    assert r.status_code == 200, r.text
    body = r.json()

    assert body["id"].startswith("lp_")
    assert (body["status"], body["solver"], body["before_source"]) == ("draft", "OR-Tools CP-SAT", "simple")
    assert body["workers"] == 6 and body["total_smv"] == 5.4
    for side in ("before", "after"):
        plan = body[side]
        assert sum(s["workers"] for s in plan["assignments"]) == 6
        assert set(plan) >= {"bottleneck_station", "bottleneck_operation_id", "cycle_time_min", "efficiency"}
    # Two single-needle operators share collar attach and placket set.
    assert {"operation_ids": ["op-02", "op-03"], "workers": 2, "smv": 1.95, "load_min": 0.975, "station": 1} in body[
        "after"
    ]["assignments"]
    assert (body["after"]["cycle_time_min"], body["after"]["bottleneck_operation_id"]) == (0.975, "op-03")
    assert (body["before"]["pieces_per_hour"], body["after"]["pieces_per_hour"]) == (29.3, 61.5)
    assert body["meets_target"] is True
    assert "Placket set" in body["explanation"]  # names, not ids, without a Gemini key
    assert body["model"] is None
    # Data-model fields for the dashboard.
    assert body["assignments"] == body["after"]["assignments"]
    assert body["pieces_per_hour"] == 61  # whole pieces: 61.5 an hour
    assert store.get("line_plans", body["id"]) == body
    (entry,) = store.query("audit_log", where=[("target", "==", body["id"])])
    assert entry["action"] == "line_plan.drafted"


def test_latest_approved_plan_is_the_before(client) -> None:
    # The seed's approved L1 plan has 10 people (one on placket set: about 54 an hour).
    body = client.post("/line-plan", json=plan_request(workers=10), headers=ENGINEER).json()
    assert body["before"]["pieces_per_hour"] == pytest.approx(54.5, abs=0.1)
    assert body["before_source"] == "given"
    assert body["before"]["assignments"][0]["operation_ids"] == ["op-01", "op-08"]


def test_current_layout_that_breaks_new_rules_falls_back_to_a_simple_split(client) -> None:
    body = client.post(
        "/line-plan", json=plan_request(workers=11, precedence=[["op-02", "op-01"]]), headers=ENGINEER
    ).json()
    assert body["before_source"] == "simple"


@pytest.mark.parametrize(
    ("overrides", "status", "message"),
    [
        ({"style_id": "ST-9"}, 404, "Style ST-9 not found"),
        ({"line_id": "L9"}, 404, "Line L9 not found"),
        ({"precedence": [["op-01", "op-99"]]}, 422, "unknown operations"),
        ({"operations": SEED_OPS + [SEED_OPS[0]]}, 422, "unique"),
        ({"operations": SEED_OPS + [{"id": "op-99", "smv": 0.5}]}, 422, "has no operation ['op-99']"),
        ({"operations": []}, 422, None),
        ({"workers": 0}, 422, None),
        ({"operations": [{"id": "op-01", "smv": 0}]}, 422, None),
    ],
)
def test_bad_line_plans_are_explained(client, overrides, status, message) -> None:
    r = client.post("/line-plan", json=plan_request(**overrides), headers=ENGINEER)
    assert r.status_code == status
    if message:
        assert message in r.json()["detail"]["message"]


def test_managers_approve_or_reject_a_draft(client, store) -> None:
    plan = client.post("/line-plan", json=plan_request(), headers=ENGINEER).json()

    assert (
        client.post(f"/line-plan/{plan['id']}/decision", json={"decision": "approve"}, headers=ENGINEER).status_code
        == 403
    )
    r = client.post(f"/line-plan/{plan['id']}/decision", json={"decision": "approve", "note": "Try it Monday"})
    assert r.status_code == 200
    assert (r.json()["status"], r.json()["decided_by"], r.json()["note"]) == ("approved", "t-manager", "Try it Monday")
    assert client.post(f"/line-plan/{plan['id']}/decision", json={"decision": "reject"}).status_code == 409
    assert client.get(f"/line-plan/{plan['id']}", headers=INSPECTOR).json()["status"] == "approved"

    # The approved plan is now the line's "before" for the next request.
    again = client.post("/line-plan", json=plan_request(), headers=ENGINEER).json()
    assert again["before_source"] == "given"
    assert again["moved_operation_ids"] == []
    # The seed's approved L1 plan was replaced; only one approved plan per line and style.
    assert store.get("line_plans", "lp-seed-L1")["status"] == "replaced"
    approved = store.query("line_plans", where=[("line_id", "==", "L1"), ("status", "==", "approved")])
    assert [p["id"] for p in approved] == [plan["id"]]
    # Approving an older draft later makes it the current layout, whatever its created_at.
    client.post(f"/line-plan/{again['id']}/decision", json={"decision": "reject"})
    older = client.post("/line-plan", json=plan_request(workers=11), headers=ENGINEER).json()
    client.post(f"/line-plan/{older['id']}/decision", json={"decision": "approve"})
    assert client.post("/line-plan", json=plan_request(workers=11), headers=ENGINEER).json()["before_source"] == "given"


def test_line_plan_roles(anon, client) -> None:
    assert anon.post("/line-plan", json=plan_request()).status_code == 401
    assert client.post("/line-plan", json=plan_request(), headers=INSPECTOR).status_code == 403
    assert client.post("/line-plan", json=plan_request()).status_code == 200  # manager
    assert client.get("/line-plan/lp_nope").status_code == 404


# --- styles -------------------------------------------------------------------------------------


def test_style_operations_in_line_order(client, anon) -> None:
    r = client.get("/styles/ST-1042/operations", headers=INSPECTOR)
    assert r.status_code == 200
    assert [o["id"] for o in r.json()] == [f"op-0{i}" for i in range(1, 9)]
    assert client.get("/styles/ST-9/operations").status_code == 404
    assert anon.get("/styles/ST-1042/operations").status_code == 401


def test_endpoints_are_in_the_openapi_docs(client) -> None:
    paths = client.get("/openapi.json").json()["paths"]
    assert {"post", "patch", "get"} <= set(paths["/time-study"]) | set(paths["/time-study/{study_id}"])
    assert "post" in paths["/line-plan"]
    assert "post" in paths["/line-plan/{plan_id}/decision"]
    assert "get" in paths["/styles/{style_id}/operations"]


# --- big videos through Cloud Storage --------------------------------------------------------------


def test_big_video_goes_through_a_signed_upload(client, gemini, monkeypatch) -> None:
    import dataclasses

    from app import uploads
    from app.config import settings

    assert (
        client.post(
            "/time-study/upload-url", json={"content_type": "video/mp4", "size": 80_000_000}, headers=ENGINEER
        ).status_code
        == 409
    )
    monkeypatch.setattr(uploads, "settings", dataclasses.replace(settings, upload_bucket="test-bucket"))
    monkeypatch.setattr(uploads, "signed_put_url", lambda uid, mime: f"https://storage.example/{uid}?sig=1")
    stored: dict[str, bytes] = {}
    deleted: list[str] = []

    def download(uid, dest, max_bytes):
        if uid not in stored:
            raise FileNotFoundError(uid)
        dest.write_bytes(stored[uid])
        return len(stored[uid])

    monkeypatch.setattr(uploads, "download", download)
    monkeypatch.setattr(uploads, "delete", deleted.append)

    r = client.post("/time-study/upload-url", json={"content_type": "video/mp4", "size": 80_000_000}, headers=ENGINEER)
    assert r.status_code == 200
    body = r.json()
    assert body["url"].startswith("https://storage.example/") and body["upload_id"].endswith(".mp4")
    assert (
        client.post(
            "/time-study/upload-url", json={"content_type": "text/plain", "size": 5}, headers=ENGINEER
        ).status_code
        == 415
    )
    assert (
        client.post(
            "/time-study/upload-url", json={"content_type": "video/mp4", "size": 5}, headers=bearer("inspector")
        ).status_code
        == 403
    )

    stored[body["upload_id"]] = b"\x00" * 4096  # what the browser PUT
    data = {"style_id": "ST-1042", "operation_id": "op-08", "line_id": "L1", "upload_id": body["upload_id"]}
    r = client.post("/time-study", data=data, headers=ENGINEER)
    assert r.status_code == 200, r.text
    assert gemini.calls[-1]["existed"] and not gemini.calls[-1]["path"].exists()  # temp file cleaned up
    assert deleted == [body["upload_id"]]
    gone = {**data, "upload_id": "0" * 32 + ".mp4"}
    assert client.post("/time-study", data=gone, headers=ENGINEER).status_code == 404
    assert client.post("/time-study", data={**data, "upload_id": "../etc/passwd"}, headers=ENGINEER).status_code == 422
    assert (
        client.post(
            "/time-study", data={k: v for k, v in data.items() if k != "upload_id"}, headers=ENGINEER
        ).status_code
        == 422
    )
