"""Anomaly model trained on good pieces, how it shares work with Gemini, and the review loop."""

from __future__ import annotations

import json

import cv2
import numpy as np
import pytest

from app.quality import anomaly, screening
from tests.conftest import bearer
from tests.synthetic_pieces import piece
from tests.test_quality import _answer, _defect, fake_gemini  # noqa: F401  (fixture)


@pytest.fixture(scope="module")
def model() -> anomaly.Model:
    return anomaly.train([piece(i) for i in range(30)], "ST-1042")


def _png(img) -> bytes:
    return cv2.imencode(".png", img)[1].tobytes()


def test_flags_defects_it_never_saw(model) -> None:
    good = [anomaly.score(model, piece(s)) for s in range(100, 110)]
    assert sum(r.flagged for r in good) <= 1  # at most one false alarm in ten good pieces
    for defect in ("stain", "hole", "missing_pocket"):
        assert all(anomaly.score(model, piece(s, defect)).flagged for s in range(100, 105)), defect


def test_the_box_is_on_the_stain(model) -> None:
    r = anomaly.score(model, piece(100, "stain"))
    ymin, xmin, ymax, xmax = r.box
    # stain centre in the synthetic photo: about (y, x) = (300, 180) of 480 -> (625, 375) of 1000
    assert ymin <= 625 <= ymax and xmin <= 375 <= xmax
    assert len(r.heatmap) == anomaly.GRID**2 and max(r.heatmap) > 1.0


def test_model_round_trips_through_a_document(model) -> None:
    doc = json.loads(json.dumps(model.to_doc()))
    assert all(not isinstance(v, list) or not v or not isinstance(v[0], list) for v in doc.values())  # Firestore
    again = anomaly.Model.from_doc(doc)
    a, b = anomaly.score(model, piece(5, "hole")), anomaly.score(again, piece(5, "hole"))
    assert a.flagged == b.flagged and a.score == pytest.approx(b.score, rel=1e-3)
    assert len(json.dumps(doc)) < 700_000  # Firestore holds 1 MB
    assert len(json.dumps({k: v for k, v in doc.items() if k != "network"})) < 200_000  # what a tablet downloads
    assert again.network.scores(anomaly.network.features(piece(5))).max() == pytest.approx(
        model.network.scores(anomaly.network.features(piece(5))).max(), rel=1e-2
    )


def test_each_light_check_covers_what_the_other_cannot(model) -> None:
    """The detail check sees marks but not where they are, so only the position check finds a missing pocket."""
    for defect in ("stain", "hole"):
        assert anomaly.ratios(model, piece(100, defect))[1].max() > 1, defect
    position, detail, _ = (r.max() for r in anomaly.ratios(model, piece(100, "missing_pocket")))
    assert position > 1 > detail


def test_the_network_check_agrees_on_where(model) -> None:
    """Its finer cells are folded onto the shared grid without losing the worst one."""
    assert anomaly.ratios(model, piece(101))[2].max() < 1
    photo = piece(100, "stain")
    grid = anomaly.ratios(model, photo)[2].reshape(anomaly.GRID, anomaly.GRID)
    row, col = np.unravel_index(grid.argmax(), grid.shape)
    # the stain is centred near (0.625, 0.375) of the photo
    assert abs((row + 1) / (anomaly.GRID + 1) - 0.625) < 0.15 and abs((col + 1) / (anomaly.GRID + 1) - 0.375) < 0.15
    cells = model.network.scores(anomaly.network.features(photo))
    assert grid.max() == pytest.approx(cells.max() / model.network.threshold)


def test_models_trained_before_the_newer_checks_still_work(model) -> None:
    doc = model.to_doc()
    for version, missing in ((1, ("detail", "network")), (2, ("network",))):
        old = anomaly.Model.from_doc({**{k: v for k, v in doc.items() if k not in missing}, "version": version})
        assert len(anomaly.ratios(old, piece(100))) == version
        assert anomaly.score(old, piece(100, "missing_pocket")).flagged


def test_without_the_network_file_the_light_checks_carry_on(model, monkeypatch) -> None:
    doc = model.to_doc()
    monkeypatch.setattr(anomaly.network, "available", lambda: False)
    assert anomaly.Model.from_doc(doc).network is None
    trained = anomaly.train([piece(i) for i in range(6)], "x")
    assert trained.network is None and "network" not in trained.to_doc()
    assert len(anomaly.ratios(trained, piece(100))) == 2


def test_too_few_photos() -> None:
    with pytest.raises(ValueError):
        anomaly.train([piece(i) for i in range(3)], "x")


def test_box_maps_back_from_the_crop() -> None:
    assert anomaly.box_to_full([0, 0, 1000, 1000], (100, 200, 300, 400), (1000, 1000)) == [100, 200, 300, 400]


# --- endpoints ------------------------------------------------------------------------------------


def _train(client, n=8, role="engineer"):
    files = [("photos", (f"good{i}.png", _png(piece(i)), "image/png")) for i in range(n)]
    return client.post("/quality/models", files=files, data={"style_id": "ST-1042"}, headers=bearer(role))


def _check(client, img):
    return client.post(
        "/quality/check",
        files={"piece": ("p.png", _png(img), "image/png"), "golden": ("g.png", _png(piece(0)), "image/png")},
        data={"style_id": "ST-1042", "line_id": "L1"},
        headers=bearer("inspector"),
    )


def test_training_endpoint(client, store) -> None:
    assert _train(client, role="inspector").status_code == 403
    assert _train(client, n=3).status_code == 422
    r = _train(client)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["trained_on"] == 8 and "bank" not in body
    assert "network" in store.get("anomaly_models", "ST-1042-front") and "network" not in body
    full = client.get("/quality/models/ST-1042", headers=bearer("inspector")).json()
    assert "detail" in full and "network" not in full  # tablets get only what they run
    assert len(full["bank"]) == full["bank_rows"] * full["dims"]
    assert client.get("/quality/models/ST-2001", headers=bearer("inspector")).status_code == 404
    assert any(a["action"] == "quality.model_trained" for a in store.query("audit_log"))


def test_flagged_area_is_sent_to_gemini_zoomed_in(client, fake_gemini) -> None:  # noqa: F811
    _train(client)
    fake_gemini.reply = _answer(defects=[_defect(type="stain", box_2d=[400, 400, 600, 600])])
    body = _check(client, piece(200, "stain")).json()
    assert body["anomaly"]["flagged"] and body["screened_by"] == "anomaly+gemini"
    assert body["gemini_zoomed_to"] == body["anomaly"]["box"]
    assert body["result"] == "fail" and body["gemini"]["defects"] == ["stain"]
    box = body["defects"][0]["box_2d"]  # moved from crop coordinates to the full photo
    assert box != [400, 400, 600, 600] and all(0 <= v <= 1000 for v in box)


def test_gemini_missing_what_the_model_flagged_goes_to_a_person(client, fake_gemini) -> None:  # noqa: F811
    _train(client)
    fake_gemini.reply = _answer(defects=[])
    body = _check(client, piece(201, "hole")).json()
    assert body["result"] == "check_by_hand"
    assert any("anomaly model" in r for r in body["reasons"])


def _label(store, n: int, anomaly_flagged: bool, gemini_result: str, true_result: str, kind="stain") -> None:
    store.add(
        "inspections",
        {
            "style_id": "ST-1042",
            "line_id": "L1",
            "date": "2026-01-05",
            "result": gemini_result,
            "source": "ai",
            "defects": [],
            "anomaly": {"flagged": anomaly_flagged},
            "gemini": {"result": gemini_result, "defects": [kind] if gemini_result == "fail" else []},
            "review": {"true_result": true_result, "true_defects": [kind] if true_result == "fail" else []},
        },
        prefix="in",
    )


def test_scores_and_when_gemini_can_be_skipped(client, store, fake_gemini) -> None:  # noqa: F811
    for i in range(25):  # 25 real stains: the model catches all, Gemini misses 5
        _label(store, i, True, "fail" if i >= 5 else "pass", "fail")
    for i in range(10):  # 10 good pieces, 2 false alarms from the model
        _label(store, i, i < 2, "pass", "pass")
    s = client.get("/quality/scores", params={"style_id": "ST-1042"}, headers=bearer("manager")).json()
    assert s["anomaly"]["recall"] == 1.0 and s["gemini"]["recall"] == 0.8
    assert s["anomaly"]["precision"] == pytest.approx(25 / 27, abs=1e-3)
    assert s["by_defect"]["stain"]["use"] == "anomaly"
    assert s["skip_gemini_when_normal"] is True

    _train(client)
    fake_gemini.calls = 0
    body = _check(client, piece(300)).json()
    assert body["result"] == "pass" and body["screened_by"] == "anomaly" and fake_gemini.calls == 0


def test_review_records_a_label(client, store, fake_gemini) -> None:  # noqa: F811
    fake_gemini.reply = _answer(defects=[_defect()])
    ins = client.post(
        "/quality/check",
        files={"piece": ("p.png", _png(piece(1)), "image/png"), "golden": ("g.png", _png(piece(0)), "image/png")},
        data={"style_id": "ST-1042", "line_id": "L1"},
        headers=bearer("inspector"),
    ).json()
    url = f"/quality/inspections/{ins['id']}/review"
    assert client.post(url, json={"agree": True}, headers=bearer("engineer")).status_code == 403
    assert client.post(url, json={"agree": False}, headers=bearer("inspector")).status_code == 422
    assert (
        client.post(
            url, json={"agree": False, "true_result": "fail", "true_defects": ["x"]}, headers=bearer("inspector")
        ).status_code
        == 422
    )
    r = client.post(
        url, json={"agree": False, "true_result": "pass", "note": "thread, not a skip"}, headers=bearer("inspector")
    )
    assert r.status_code == 200
    assert r.json()["review"]["true_result"] == "pass" and r.json()["review"]["true_defects"] == []
    s = screening.scores(store, "ST-1042")
    assert s["labelled"] == 1 and s["gemini"]["fp"] == 1


def test_offline_results_upload(client, store) -> None:
    rows = [
        {
            "style_id": "ST-1042",
            "line_id": "L1",
            "checked_at": "2026-01-05T10:00:00",
            "flagged": True,
            "score": 2.0,
            "threshold": 1.0,
            "box": [1, 2, 3, 4],
        },
        {
            "style_id": "ST-1042",
            "line_id": "L1",
            "checked_at": "2026-01-05T10:01:00",
            "flagged": False,
            "score": 0.4,
            "threshold": 1.0,
        },
    ]
    r = client.post("/quality/offline", json=rows, headers=bearer("inspector"))
    assert r.status_code == 200, r.text
    saved = [store.get("inspections", i) for i in r.json()["saved"]]
    assert [d["result"] for d in saved] == ["check_by_hand", "pass"]
    assert all(d["source"] == "offline" and d["date"] == "2026-01-05" for d in saved)


def test_inspector_records_a_result_by_voice(client, store) -> None:
    body = {
        "style_id": "ST-1042",
        "line_id": "L1",
        "result": "fail",
        "defects": [
            {"type": "stain", "severity": "minor", "location": "left pocket"},
            {"type": "skipped_stitches", "severity": "major", "location": "placket", "likely_operation_id": "op-03"},
        ],
    }
    r = client.post("/quality/manual", json=body, headers=bearer("inspector"))
    assert r.status_code == 200, r.text
    doc = r.json()
    assert doc["result"] == "fail" and doc["source"] == "voice" and doc["likely_operation_id"] == "op-03"
    only_minor = {**body, "defects": [body["defects"][0]]}
    assert client.post("/quality/manual", json=only_minor, headers=bearer("inspector")).json()["result"] == "pass"
    bad = {**body, "defects": [{"type": "rainbow"}]}
    assert client.post("/quality/manual", json=bad, headers=bearer("inspector")).status_code == 422
    assert client.post("/quality/manual", json=body, headers=bearer("manager")).status_code == 403
