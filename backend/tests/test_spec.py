"""Unit tests for size-chart spec check and batch ship/hold."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.measurement.spec import (
    SizeChart,
    check_batch,
    check_garment,
    check_measurement,
    load_size_chart,
)
from app.measurement.store import clear_batches, get_batch

client = TestClient(app)

CHART = SizeChart.from_dict(
    {
        "style_id": "tee-classic",
        "size": "M",
        "ship_pass_rate_threshold": 0.8,
        "measurements": {
            "chest": {"target": 52.0, "tolerance": 1.0},
            "body_length": {"target": 70.0, "tolerance": 1.5},
            "sleeve": {"target": 22.0, "tolerance": 1.0},
            "hem": {"target": 52.0, "tolerance": 1.0},
        },
    }
)


@pytest.fixture(autouse=True)
def _clean_store() -> None:
    clear_batches()


def test_load_sample_buyer_chart() -> None:
    chart = load_size_chart()
    assert chart.style_id == "tee-classic"
    assert chart.size == "M"
    assert "chest" in chart.measurements
    assert chart.measurements["chest"].target == 52.0


def test_load_chart_csv(tmp_path: Path) -> None:
    path = tmp_path / "chart.csv"
    path.write_text(
        "style_id,size,measurement,target,tolerance,ship_pass_rate_threshold\n"
        "tee-classic,M,chest,52,1,0.8\n"
        "tee-classic,M,body_length,70,1.5,0.8\n",
        encoding="utf-8",
    )
    chart = load_size_chart(path)
    assert chart.measurements["chest"].tolerance == 1.0
    assert chart.ship_pass_rate_threshold == 0.8


def test_measurement_pass_fail_and_hand() -> None:
    assert check_measurement("chest", 52.4, CHART).status == "pass"
    assert check_measurement("chest", 54.0, CHART).status == "fail"
    assert check_measurement("chest", 52.0, CHART, source_status="check_by_hand").status == "check_by_hand"
    assert check_measurement("chest", None, CHART).status == "check_by_hand"


def test_garment_fail_beats_hand() -> None:
    g = check_garment(
        "g1",
        {"chest": 60.0, "body_length": 70.0, "sleeve": 22.0, "hem": 52.0},
        CHART,
        source_status={"sleeve": "check_by_hand"},
    )
    assert g.status == "fail"


def test_batch_of_five_pass_rate_and_recommendation() -> None:
    """Done-when: five garments → per-garment results, pass rate, recommendation."""
    payloads = [
        # 4 pass, 1 fail → 80% with threshold 0.8 → ship
        {"chest": 52.0, "body_length": 70.0, "sleeve": 22.0, "hem": 52.0},
        {"chest": 52.5, "body_length": 69.5, "sleeve": 21.5, "hem": 51.5},
        {"chest": 51.2, "body_length": 70.8, "sleeve": 22.4, "hem": 52.3},
        {"chest": 52.0, "body_length": 71.0, "sleeve": 22.0, "hem": 52.0},
        {"chest": 56.0, "body_length": 70.0, "sleeve": 22.0, "hem": 52.0},  # chest fail
    ]
    garments = [check_garment(f"g{i}", m, CHART) for i, m in enumerate(payloads, start=1)]
    batch = check_batch("batch-demo", garments, CHART)

    assert len(batch.garments) == 5
    assert batch.pass_rate == pytest.approx(0.8)
    assert batch.failures_by_measurement["chest"] == 1
    assert batch.recommendation == "ship"
    assert batch.garments[-1].status == "fail"


def test_batch_hold_when_below_threshold() -> None:
    garments = [
        check_garment("a", {"chest": 52.0, "body_length": 70.0, "sleeve": 22.0, "hem": 52.0}, CHART),
        check_garment("b", {"chest": 60.0, "body_length": 70.0, "sleeve": 22.0, "hem": 52.0}, CHART),
        check_garment("c", {"chest": 60.0, "body_length": 70.0, "sleeve": 22.0, "hem": 52.0}, CHART),
        check_garment("d", {"chest": 60.0, "body_length": 70.0, "sleeve": 22.0, "hem": 52.0}, CHART),
        check_garment("e", {"chest": 60.0, "body_length": 70.0, "sleeve": 22.0, "hem": 52.0}, CHART),
    ]
    batch = check_batch("hold-me", garments, CHART, ship_pass_rate_threshold=0.8)
    assert batch.pass_rate == pytest.approx(0.2)
    assert batch.recommendation == "hold"


def test_batch_hold_when_hand_check_present() -> None:
    garments = [
        check_garment("a", {"chest": 52.0, "body_length": 70.0, "sleeve": 22.0, "hem": 52.0}, CHART),
        check_garment(
            "b",
            {"chest": 52.0, "body_length": 70.0, "sleeve": 22.0, "hem": 52.0},
            CHART,
            source_status={"chest": "check_by_hand"},
        ),
    ]
    batch = check_batch("hand", garments, CHART, ship_pass_rate_threshold=0.5)
    assert batch.recommendation == "hold"


def test_post_measurement_check_and_get_batch() -> None:
    payload = {
        "batch_id": "api-batch-1",
        "garments": [
            {
                "garment_id": f"g{i}",
                "measurements": {
                    "chest": 52.0 if i < 5 else 58.0,
                    "body_length": 70.0,
                    "sleeve": 22.0,
                    "hem": 52.0,
                },
            }
            for i in range(1, 6)
        ],
    }
    r = client.post("/measurement/check", json=payload)
    assert r.status_code == 200
    body = r.json()
    assert body["batch_id"] == "api-batch-1"
    assert len(body["garments"]) == 5
    assert body["pass_rate"] == pytest.approx(0.8)
    assert body["recommendation"] == "ship"
    assert "chest" in body["failures_by_measurement"]

    stored = client.get("/batches/api-batch-1")
    assert stored.status_code == 200
    assert stored.json()["batch_id"] == "api-batch-1"
    assert get_batch("api-batch-1") is not None


def test_get_batch_404() -> None:
    assert client.get("/batches/missing").status_code == 404


def test_get_default_chart() -> None:
    r = client.get("/measurement/chart")
    assert r.status_code == 200
    assert r.json()["style_id"] == "tee-classic"


def test_sample_chart_file_is_valid_json() -> None:
    path = Path(__file__).resolve().parents[2] / "samples" / "charts" / "buyer_tshirt_m.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    assert SizeChart.from_dict(data).measurements["sleeve"].target == 22.0
