"""Unit tests for size-chart spec check and batch ship/hold."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.measurement.spec import (
    SizeChart,
    check_batch,
    check_garment,
    check_measurement,
    load_size_chart,
)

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


def test_load_sample_buyer_chart() -> None:
    chart = load_size_chart()
    assert chart.style_id == "ST-1042"
    assert chart.size == "M"
    assert chart.measurements["chest_width"].target == 54.0


def test_chart_from_the_seed_style(store) -> None:
    style = store.get("styles", "ST-1042")
    chart = SizeChart.from_style(style, "L")
    assert chart.measurements["chest_width"].target == 57.0
    assert chart.measurements["chest_width"].tolerance == 1.0
    assert chart.ship_pass_rate_threshold == 0.9
    # The file chart and the seed agree for size M
    assert SizeChart.from_style(style, "M").measurements == load_size_chart().measurements
    with pytest.raises(KeyError):
        SizeChart.from_style(style, "XXL")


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
