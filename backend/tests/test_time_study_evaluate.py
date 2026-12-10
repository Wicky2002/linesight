"""Unit tests for iou() and match_cycles() in app.time_study.evaluate."""

from __future__ import annotations

import pytest

from app.time_study.evaluate import Match, iou, match_cycles


def test_iou_identical_spans() -> None:
    assert iou((0.0, 10.0), (0.0, 10.0)) == pytest.approx(1.0)
    assert iou((5.0, 5.0), (5.0, 5.0)) == 0.0


def test_iou_no_overlap() -> None:
    assert iou((0.0, 10.0), (15.0, 25.0)) == 0.0
    assert iou((0.0, 10.0), (10.0, 20.0)) == 0.0


def test_iou_partial_overlap() -> None:
    assert iou((0.0, 10.0), (5.0, 15.0)) == pytest.approx(5.0 / 15.0)
    assert iou((5.0, 15.0), (0.0, 10.0)) == pytest.approx(5.0 / 15.0)
    assert iou((0.0, 10.0), (2.0, 10.0)) == pytest.approx(0.8)


def test_match_cycles_identical_spans() -> None:
    spans = [(0.0, 10.0), (10.0, 22.0), (22.0, 30.0)]
    assert match_cycles(spans, spans) == Match(
        pairs=(((0.0, 10.0), (0.0, 10.0)), ((10.0, 22.0), (10.0, 22.0)), ((22.0, 30.0), (22.0, 30.0))),
        missed=(),
        extra=(),
    )


def test_match_cycles_no_overlap() -> None:
    truth = [(0.0, 10.0), (10.0, 20.0)]
    found = [(20.0, 30.0), (35.0, 45.0)]
    assert match_cycles(truth, found) == Match(
        pairs=(),
        missed=((0.0, 10.0), (10.0, 20.0)),
        extra=((20.0, 30.0), (35.0, 45.0)),
    )


def test_match_cycles_partial_overlap_above_and_below_threshold() -> None:
    truth = [(0.0, 10.0), (20.0, 30.0)]
    # First pair has IoU = 8 / 12 = 0.667 (>= 0.5); second pair has IoU = 4 / 16 = 0.25 (< 0.5).
    found = [(2.0, 12.0), (26.0, 36.0)]
    assert match_cycles(truth, found) == Match(
        pairs=(((0.0, 10.0), (2.0, 12.0)),),
        missed=((20.0, 30.0),),
        extra=((26.0, 36.0),),
    )


def test_match_cycles_two_short_true_cycles_merged_into_one_found_cycle() -> None:
    # Unequal contiguous short cycles merged: longer half reaches IoU 11/20 = 0.55, shorter is 9/20 = 0.45.
    m = match_cycles([(0.0, 9.0), (9.0, 20.0)], [(0.0, 20.0)])
    assert m == Match(
        pairs=(((9.0, 20.0), (0.0, 20.0)),),
        missed=((0.0, 9.0),),
        extra=(),
    )

    # Equal contiguous short cycles merged: both have IoU 0.5, but one-to-one matching pairs only one.
    m_equal = match_cycles([(0.0, 10.0), (10.0, 20.0)], [(0.0, 20.0)])
    assert len(m_equal.pairs) == 1
    assert len(m_equal.missed) == 1
    assert m_equal.extra == ()

    # Two short cycles with a gap merged into one long span: each has IoU 8/20 = 0.4 (< 0.5), so neither pairs.
    m_gapped = match_cycles([(0.0, 8.0), (12.0, 20.0)], [(0.0, 20.0)])
    assert m_gapped == Match(
        pairs=(),
        missed=((0.0, 8.0), (12.0, 20.0)),
        extra=((0.0, 20.0),),
    )
