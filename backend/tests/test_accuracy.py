"""Tape vs LineSight comparison (#10), run on the made-up example files."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.measurement.accuracy import (
    EXAMPLE_LINESIGHT_JSON,
    EXAMPLE_TAPE_CSV,
    compare_to_tape,
    is_example_source,
    load_linesight_json,
    load_tape_csv,
    write_results_md,
)


def example_report():
    return compare_to_tape(
        load_tape_csv(EXAMPLE_TAPE_CSV),
        load_linesight_json(EXAMPLE_LINESIGHT_JSON),
        is_example=is_example_source(EXAMPLE_LINESIGHT_JSON),
    )


def test_example_files_load_with_the_seed_point_names() -> None:
    tape = load_tape_csv(EXAMPLE_TAPE_CSV)
    assert sum(1 for g in tape if g.garment_id != "faulty-demo") >= 5
    faulty = next(g for g in tape if g.garment_id == "faulty-demo")
    assert faulty.measurements["sleeve_length"] == pytest.approx(20.0)
    assert set(faulty.measurements) == {"chest_width", "body_length", "sleeve_length"}


def test_compare_gives_error_per_point_and_time() -> None:
    report = example_report()
    assert report.n_garments == 5
    assert set(report.mean_abs_error_by_point) == {"chest_width", "body_length", "sleeve_length"}
    assert report.mean_time_s is not None


def test_faulty_demo_fails_on_the_short_sleeve() -> None:
    faulty = example_report().faulty
    assert faulty is not None
    assert faulty["spec_status"] == "fail"
    assert faulty["failed_measurements"] == ["sleeve_length"]
    assert faulty["fails_for_right_reasons"] is True


def test_a_report_from_example_data_says_so(tmp_path: Path) -> None:
    assert is_example_source(EXAMPLE_LINESIGHT_JSON)
    text = write_results_md(example_report(), tmp_path / "measurement.md").read_text(encoding="utf-8")
    assert "EXAMPLE DATA, NOT MEASURED" in text
    assert "Failed for the right reason? | **Yes**" in text
