"""Inline quality check: decision rules, the blur gate and the endpoint (Gemini faked)."""

import dataclasses
import json
from types import SimpleNamespace

import cv2
import httpx
import numpy as np
import pytest

from app import gemini
from app.quality.check import interpret
from tests.conftest import bearer

INSPECTOR = bearer("inspector")

GOOD_PHOTO = {"readable": True, "sharpness": 500.0, "brightness": 120.0, "ok": True}
OPS = {"op-02", "op-05"}


def _png(sharp: bool) -> bytes:
    rng = np.random.default_rng(0)
    img = rng.integers(0, 255, (400, 400, 3), dtype=np.uint8)
    if not sharp:
        img = cv2.GaussianBlur(np.full_like(img, 128), (31, 31), 0)
    return cv2.imencode(".png", img)[1].tobytes()


def _answer(**kw) -> dict:
    return {"photo_usable": True, "same_garment_view": True, "defects": [], "confidence": 0.9, "notes": "", **kw}


def _defect(**kw) -> dict:
    return {
        "type": "skipped_stitches",
        "description": "gap in collar seam",
        "box_2d": [100, 200, 300, 400],
        "severity": "major",
        "likely_operation_id": "op-02",
        "confidence": 0.8,
        **kw,
    }


def test_clean_piece_passes() -> None:
    r = interpret(_answer(), GOOD_PHOTO, OPS)
    assert r.result == "pass" and not r.check_by_hand


def test_major_defect_fails_and_names_the_step() -> None:
    r = interpret(_answer(defects=[_defect()]), GOOD_PHOTO, OPS)
    assert r.result == "fail"
    assert r.likely_operation_id == "op-02"
    assert r.defects[0].box_2d == [100, 200, 300, 400]


def test_minor_only_passes_but_is_listed() -> None:
    r = interpret(_answer(defects=[_defect(type="loose_threads", severity="minor")]), GOOD_PHOTO, OPS)
    assert r.result == "pass" and len(r.defects) == 1


@pytest.mark.parametrize(
    "answer",
    [_answer(confidence=0.3), _answer(photo_usable=False), _answer(same_garment_view=False)],
)
def test_unsure_goes_to_check_by_hand(answer) -> None:
    r = interpret({**answer, "defects": [_defect()]}, GOOD_PHOTO, OPS)
    assert r.result == "check_by_hand" and r.check_by_hand and r.reasons


def test_bad_values_are_clamped_and_unknown_ops_dropped() -> None:
    r = interpret(
        _answer(defects=[_defect(box_2d=[-5, 10, 2000, 50, 9], confidence=7, likely_operation_id="op-99")]),
        GOOD_PHOTO,
        OPS,
    )
    d = r.defects[0]
    assert d.box_2d == [0, 10, 1000, 50] and d.confidence == 1 and d.likely_operation_id is None


@pytest.fixture
def fake_gemini(monkeypatch):
    def fake(contents, schema, system=None, model=None):
        fake.calls += 1
        return fake.reply

    fake.calls = 0
    fake.reply = _answer(defects=[_defect()])
    monkeypatch.setattr(gemini, "generate_json", fake)
    monkeypatch.setattr(gemini, "image_part", lambda data, mime, **k: f"<{mime} {len(data)} bytes>")
    return fake


def _post(client, piece: bytes, **form):
    return client.post(
        "/quality/check",
        files={"piece": ("piece.png", piece, "image/png"), "golden": ("golden.png", _png(True), "image/png")},
        data={"style_id": "ST-1042", "line_id": "L1", **form},
        headers=INSPECTOR,
    )


def test_endpoint_saves_inspection_and_audit(client, fake_gemini, store) -> None:
    r = _post(client, _png(True))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["result"] == "fail" and body["source"] == "ai"
    assert store.get("inspections", body["id"])["likely_operation_id"] == "op-02"
    entry = next(a for a in store.query("audit_log") if a["action"] == "quality.check")
    assert entry["by"] == "t-inspector" and entry["confidence"] == 0.9 and entry["model"]
    assert body["inspector_id"] == "t-inspector"
    listed = client.get("/quality/inspections", params={"line_id": "L1", "limit": 1}).json()
    assert listed[0]["id"] == body["id"]


def test_audit_names_the_model_that_answered(client, monkeypatch, store) -> None:
    """The main model times out and the backup answers: the check works and the log says which one it was."""

    class Models:
        def generate_content(self, *, model, contents, config):
            if model == "gemini-main":
                raise httpx.ReadTimeout("The read operation timed out")
            return SimpleNamespace(text=json.dumps(_answer(defects=[_defect()])))

    fast = dataclasses.replace(gemini.settings, gemini_model="gemini-main", gemini_fallback_model="gemini-backup")
    monkeypatch.setattr(gemini, "settings", fast)
    monkeypatch.setattr(gemini, "_client", lambda: SimpleNamespace(models=Models()))
    monkeypatch.setattr(gemini, "last_model_used", None)

    r = _post(client, _png(True))
    assert r.status_code == 200, r.text
    assert "model" not in r.json()
    entry = next(a for a in store.query("audit_log") if a["target"] == r.json()["id"])
    assert entry["model"] == "gemini-backup"


def test_blurry_photo_skips_gemini(client, fake_gemini, store) -> None:
    r = _post(client, _png(False))
    assert r.status_code == 200
    assert r.json()["result"] == "check_by_hand"
    assert fake_gemini.calls == 0
    entry = next(a for a in store.query("audit_log") if a["target"] == r.json()["id"])
    assert entry["model"] is None


def test_endpoint_validates_inputs(client, fake_gemini) -> None:
    assert _post(client, _png(True), style_id="NOPE").status_code == 404
    r = client.post(
        "/quality/check",
        files={"piece": ("a.txt", b"hello", "text/plain"), "golden": ("g.png", _png(True), "image/png")},
        data={"style_id": "ST-1042", "line_id": "L1"},
        headers=INSPECTOR,
    )
    assert r.status_code == 415


def test_enhance_enlarges_small_photos_and_keeps_proportions():
    import cv2
    import numpy as np

    from app.quality.check import enhance

    small = np.full((224, 336, 3), 200, np.uint8)
    out = enhance(cv2.imencode(".jpg", small)[1].tobytes())
    img = cv2.imdecode(np.frombuffer(out, np.uint8), cv2.IMREAD_COLOR)
    assert img.shape[:2] == (768, 1152)
    assert enhance(b"not an image") is None
