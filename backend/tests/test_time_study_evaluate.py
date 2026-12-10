"""iou() and match_cycles() in app.time_study.evaluate: how found cycles pair with stopwatch ones."""

from __future__ import annotations

import pytest

from app.time_study.evaluate import MIN_IOU, iou, match_cycles

# --- identical spans ------------------------------------------------------------------------


def test_identical_spans_have_iou_one() -> None:
    assert iou((2.0, 12.0), (2.0, 12.0)) == 1.0


def test_identical_cycles_all_pair() -> None:
    truth = [(0.0, 10.0), (10.0, 21.0), (21.0, 30.0)]
    m = match_cycles(truth, list(truth))
    assert m.pairs == tuple((t, t) for t in truth)
    assert m.missed == ()
    assert m.extra == ()


# --- no overlap -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ((0.0, 10.0), (20.0, 30.0)),  # apart
        ((0.0, 10.0), (10.0, 20.0)),  # touching at one instant only
    ],
)
def test_spans_that_do_not_overlap_have_iou_zero(a, b) -> None:
    assert iou(a, b) == 0.0
    assert iou(b, a) == 0.0


def test_cycles_that_do_not_overlap_are_missed_and_extra() -> None:
    m = match_cycles([(0.0, 10.0)], [(20.0, 30.0)])
    assert m.pairs == ()
    assert m.missed == ((0.0, 10.0),)
    assert m.extra == ((20.0, 30.0),)


# --- partial overlap ------------------------------------------------------------------------


def test_partial_overlap_is_intersection_over_union() -> None:
    # intersection 2..10 = 8 s, union 0..12 = 12 s
    assert iou((0.0, 10.0), (2.0, 12.0)) == pytest.approx(8 / 12)
    assert iou((2.0, 12.0), (0.0, 10.0)) == pytest.approx(8 / 12)


def test_partial_overlap_above_the_threshold_pairs() -> None:
    m = match_cycles([(0.0, 10.0)], [(2.0, 12.0)])
    assert m.pairs == (((0.0, 10.0), (2.0, 12.0)),)
    assert m.missed == ()
    assert m.extra == ()


def test_partial_overlap_below_the_threshold_does_not_pair() -> None:
    # intersection 6..10 = 4 s, union 0..16 = 16 s -> 0.25
    assert iou((0.0, 10.0), (6.0, 16.0)) == pytest.approx(0.25)
    assert iou((0.0, 10.0), (6.0, 16.0)) < MIN_IOU
    m = match_cycles([(0.0, 10.0)], [(6.0, 16.0)])
    assert m.pairs == ()
    assert m.missed == ((0.0, 10.0),)
    assert m.extra == ((6.0, 16.0),)


# --- two short true cycles merged into one long found cycle ---------------------------------


def test_a_merged_cycle_pairs_with_only_one_true_cycle() -> None:
    # Each true cycle covers exactly half of the merged one: IoU 0.5, right at MIN_IOU.
    truth = [(0.0, 10.0), (10.0, 20.0)]
    merged = (0.0, 20.0)
    assert iou(truth[0], merged) == pytest.approx(0.5)
    assert iou(truth[1], merged) == pytest.approx(0.5)

    m = match_cycles(truth, [merged])
    assert len(m.pairs) == 1  # a found cycle is used once
    ((paired_truth, paired_found),) = m.pairs
    assert paired_found == merged
    assert paired_truth in truth
    assert m.missed == tuple(t for t in truth if t != paired_truth)
    assert m.extra == ()


def test_a_merged_cycle_pairs_with_the_true_cycle_it_overlaps_most() -> None:
    truth = [(0.0, 8.0), (8.0, 10.0)]  # IoU with the merged cycle: 0.8 and 0.2
    m = match_cycles(truth, [(0.0, 10.0)])
    assert m.pairs == (((0.0, 8.0), (0.0, 10.0)),)
    assert m.missed == ((8.0, 10.0),)
    assert m.extra == ()


def test_a_merged_cycle_much_longer_than_each_true_cycle_pairs_with_none() -> None:
    # Each 5 s true cycle covers at most a third of the 15 s found cycle, below MIN_IOU.
    truth = [(0.0, 5.0), (5.0, 10.0)]
    m = match_cycles(truth, [(0.0, 15.0)])
    assert m.pairs == ()
    assert m.missed == tuple(truth)
    assert m.extra == ((0.0, 15.0),)
