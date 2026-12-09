"""POST /measurement/check, /batches: shared store, roles, audit log and the batch.measured trigger."""

from __future__ import annotations

import cv2
import pytest

from app.measurement import points
from tests.conftest import bearer
from tests.test_points import POLO, fake_gemini, polo_photo

L_POLO = {"chest_width": 57.0, "body_length": 74.0, "sleeve_length": 23.0}


def jpeg(sizes: dict[str, float]) -> bytes:
    return cv2.imencode(".jpg", polo_photo(sizes))[1].tobytes()


@pytest.fixture
def gemini(monkeypatch):
    """Point the measurement at a fake Gemini that answers for the given garment sizes."""

    def use(sizes: dict[str, float]) -> None:
        monkeypatch.setattr(points, "call_gemini_points", fake_gemini(sizes))

    use(POLO)
    return use


def check(client, sizes=POLO, size="M", batch="B-200", role="inspector", **form):
    data = {"style_id": "ST-1042", "line_id": "L1", "size": size, "batch_id": batch, **form}
    return client.post(
        "/measurement/check",
        files={"photo": ("polo.jpg", jpeg(sizes), "image/jpeg")},
        data=data,
        headers=bearer(role),
    )


def test_a_good_polo_passes_and_starts_a_batch(client, store, gemini) -> None:
    r = check(client)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["result"] == "pass"
    assert [m["point"] for m in body["measurements"]] == ["chest_width", "body_length", "sleeve_length"]
    for m in body["measurements"]:
        assert m["value_cm"] == pytest.approx(m["spec_cm"], abs=0.5)
        assert len(m["points"]) == 2
    assert body["annotated_image"].startswith("data:image/jpeg;base64,")
    assert body["batch"]["pieces_measured"] == 1 and body["batch"]["status"] == "measuring"
    assert store.get("measurements", body["id"])["inspector_id"] == "t-inspector"
    assert [a["action"] for a in store.query("audit_log") if a["target"] == body["id"]] == ["measurement.checked"]


def test_a_short_sleeve_fails_and_is_recorded_on_the_batch(client, gemini) -> None:
    gemini({**POLO, "sleeve_length": 20.0})
    body = check(client).json()
    assert body["result"] == "fail"
    assert any("sleeve length" in r for r in body["reasons"])
    assert body["batch"]["failed_points"][0]["point"] == "sleeve_length"


def test_a_complete_sample_gets_a_status_and_runs_batch_workflows(client, store, gemini, monkeypatch) -> None:
    from app.agents import runtime

    events = []
    monkeypatch.setattr(runtime, "trigger_event", lambda s, event, target, by=None: events.append((event, target)))
    for _ in range(4):
        assert check(client, batch="B-300").json()["batch"]["status"] == "measuring"
    gemini({**POLO, "chest_width": 58.0})
    last = check(client, batch="B-300").json()["batch"]
    assert last["pieces_measured"] == 5 and last["pieces_passed"] == 4
    assert last["pass_rate"] == 0.8 and last["status"] == "fail"  # ST-1042 needs 90%
    assert events == [("batch.measured", "B-300")]


def test_roles_and_bad_input(client, gemini) -> None:
    assert check(client, role="manager").status_code == 403
    assert check(client, size="XXL").status_code == 422
    assert check(client, batch="B-101", size="L").status_code == 409  # the seed batch B-101 is size M
    assert check(client, batch="B-101").status_code == 200
    bad = client.post(
        "/measurement/check",
        files={"photo": ("x.txt", b"hello", "text/plain")},
        data={"style_id": "ST-1042", "line_id": "L1", "size": "M", "batch_id": "B-1"},
        headers=bearer("inspector"),
    )
    assert bad.status_code == 415


def test_batches_list_and_decision(client, store, gemini) -> None:
    check(client, batch="B-400")
    ids = [b["id"] for b in client.get("/batches").json()]
    assert {"B-101", "B-102", "B-103", "B-400"} <= set(ids)
    assert (
        client.post("/batches/B-102/decision", json={"ship_decision": "hold"}, headers=bearer("inspector")).status_code
        == 403
    )
    r = client.post("/batches/B-102/decision", json={"ship_decision": "hold"}, headers=bearer("merchandiser"))
    assert r.status_code == 200 and r.json()["ship_decision"] == "hold"
    assert any(a["action"] == "batch.hold" for a in store.query("audit_log"))
    assert client.get("/batches/nope").status_code == 404


def test_without_gemini_the_garment_goes_to_a_hand_check(client, monkeypatch) -> None:
    # Real call_gemini_points with no key: no crash, a hand check with the reason.
    body = check(client).json()
    assert body["result"] == "check_by_hand"
    assert "GEMINI_API_KEY" in body["reasons"][0]
