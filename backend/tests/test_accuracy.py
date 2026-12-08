"""Tests for tape vs LineSight accuracy comparison and faulty demo."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.measurement.accuracy import (
    compare_to_tape,
    load_linesight_json,
    load_tape_csv,
    render_results_markdown,
    write_results_md,
)


def test_load_tape_has_five_plus_and_faulty() -> None:
    tape = load_tape_csv()
    ids = [g.garment_id for g in tape]
    assert len(tape) >= 6
    assert "faulty-demo" in ids
    assert sum(1 for g in tape if g.garment_id != "faulty-demo") >= 5
    faulty = next(g for g in tape if g.garment_id == "faulty-demo")
    assert faulty.measurements["sleeve"] == pytest.approx(20.0)


def test_compare_mean_error_and_time() -> None:
    report = compare_to_tape(load_tape_csv(), load_linesight_json())
    assert report.n_garments == 5
    assert report.mean_abs_error_cm < 0.5
    assert report.mean_time_s is not None
    assert 5.0 < report.mean_time_s < 15.0
    for name in ("chest", "body_length", "sleeve", "hem"):
        assert name in report.mean_abs_error_by_point


def test_faulty_demo_fails_for_right_reasons() -> None:
    report = compare_to_tape(load_tape_csv(), load_linesight_json())
    assert report.faulty is not None
    assert report.faulty["fails_for_right_reasons"] is True
    assert "sleeve" in report.faulty["failed_measurements"]
    assert report.faulty["stain_detected"] is True
    assert report.faulty["spec_status"] == "fail"


def test_write_results_md(tmp_path: Path) -> None:
    report = compare_to_tape(load_tape_csv(), load_linesight_json())
    out = write_results_md(report, tmp_path / "results.md")
    text = out.read_text(encoding="utf-8")
    assert "Mean absolute error" in text
    assert "faulty-demo" in text
    assert "Fails for the right reasons: **True**" in text
    assert render_results_markdown(report).startswith("# Results")
