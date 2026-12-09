import pytest

from app.time_study.smv import NoAcceptedCyclesError, compute_smv, flag_unusual_cycles

# Label attach, 8 cycles, from the frontend's sample time study (PR #33): cycle 3 is the slow one.
LABEL_ATTACH = {1: 15.2, 2: 15.9, 3: 22.4, 4: 15.0, 5: 15.6, 6: 16.1, 7: 15.4, 8: 15.8}


def test_normal_case_uses_mean_rating_and_allowance() -> None:
    cycles = {1: 30.0, 2: 31.0, 3: 29.0, 4: 30.0}
    result = compute_smv(cycles, rating=1.1, allowance=0.15)

    assert result.observed_s == pytest.approx(30.0)
    assert result.observed_min == pytest.approx(0.5)
    assert result.basic_min == pytest.approx(0.55)
    assert result.smv == 0.63  # 0.55 × 1.15 = 0.6325
    assert result.accepted == (1, 2, 3, 4)
    assert result.excluded == ()
    assert result.flags == ()


def test_defaults_are_100_percent_rating_and_15_percent_allowance() -> None:
    result = compute_smv({1: 60.0, 2: 60.0, 3: 60.0})
    assert (result.rating, result.allowance) == (1.0, 0.15)
    assert result.smv == 1.15


def test_smv_is_minutes_rounded_to_two_decimals() -> None:
    result = compute_smv(LABEL_ATTACH)
    assert result.observed_min == pytest.approx(131.4 / 8 / 60)
    assert result.smv == 0.31  # 0.3148 before rounding
    assert result.median_cycle_s == pytest.approx(15.7)


def test_outlier_cycle_is_flagged_not_dropped() -> None:
    result = compute_smv(LABEL_ATTACH)

    assert [(f.index, f.kind) for f in result.flags] == [(3, "slow")]
    assert result.flags[0].reason.startswith("Cycle 3 is 43% slower than the median")
    assert 3 in result.accepted


def test_fast_cycle_is_flagged_too() -> None:
    flags = flag_unusual_cycles({1: 20.0, 2: 20.5, 3: 19.5, 4: 10.0, 5: 20.0})
    assert [(f.index, f.kind) for f in flags] == [(4, "fast")]


def test_iqr_rule_catches_outliers_inside_the_median_band() -> None:
    # Cycle 6 is only 18% above the median, but far outside a very tight spread.
    cycles = {1: 10.0, 2: 10.1, 3: 9.9, 4: 10.0, 5: 10.05, 6: 11.8}
    assert [f.index for f in flag_unusual_cycles(cycles)] == [6]
    assert flag_unusual_cycles(cycles, iqr_factor=100) == ()


def test_median_threshold_is_configurable() -> None:
    assert flag_unusual_cycles(LABEL_ATTACH, max_deviation=0.5, iqr_factor=100) == ()
    assert [f.index for f in flag_unusual_cycles(LABEL_ATTACH, max_deviation=0.02, iqr_factor=100)] == [1, 3, 4, 6]


def test_tight_cycles_do_not_flag_tiny_differences() -> None:
    # Most cycles identical: the IQR is zero, but 0.1 s is noise, not an outlier.
    cycles = {i: 15.0 for i in range(1, 9)} | {7: 15.1}
    assert flag_unusual_cycles(cycles) == ()


def test_too_few_cycles_are_never_flagged() -> None:
    assert flag_unusual_cycles({1: 10.0, 2: 30.0}) == ()


def test_excluded_cycle_changes_the_smv() -> None:
    kept = compute_smv(LABEL_ATTACH)
    without_3 = compute_smv(LABEL_ATTACH, exclude=[3])

    assert without_3.accepted == (1, 2, 4, 5, 6, 7, 8)
    assert without_3.excluded == (3,)
    assert without_3.observed_s == pytest.approx(109.0 / 7)
    assert without_3.smv == 0.30
    assert without_3.smv < kept.smv
    assert without_3.median_cycle_s == kept.median_cycle_s
    # The flag stays visible so the engineer can see why cycle 3 was dropped.
    assert [f.index for f in without_3.flags] == [3]


def test_excluding_the_same_cycle_twice_counts_once() -> None:
    assert compute_smv({1: 10.0, 2: 11.0, 3: 12.0}, exclude=[3, 3]).excluded == (3,)


def test_smv_rounds_half_up() -> None:
    # 37.5 s = 0.625 min, which a plain round() would turn into 0.62.
    assert compute_smv({1: 37.5, 2: 37.5}, allowance=0).smv == 0.63


def test_empty_input_is_reported_clearly() -> None:
    with pytest.raises(NoAcceptedCyclesError, match="none were found"):
        compute_smv({})
    assert flag_unusual_cycles({}) == ()


def test_excluding_every_cycle_is_reported_clearly() -> None:
    with pytest.raises(NoAcceptedCyclesError, match="all were excluded"):
        compute_smv({1: 10.0, 2: 11.0}, exclude={1, 2})


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"rating": 0}, "rating"),
        ({"rating": float("nan")}, "rating"),
        ({"allowance": float("inf")}, "allowance"),
        ({"max_deviation": float("nan")}, "max_deviation"),
        ({"allowance": -0.1}, "allowance"),
        ({"exclude": [9]}, r"do not exist: \[9\]"),
        ({"max_deviation": 0}, "max_deviation"),
        ({"iqr_factor": -1}, "iqr_factor"),
    ],
)
def test_impossible_settings_are_rejected(kwargs: dict, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        compute_smv({1: 10.0, 2: 11.0, 3: 12.0}, **kwargs)


@pytest.mark.parametrize("bad", [0.0, -1.0, float("nan"), float("inf")])
def test_non_positive_durations_are_rejected(bad: float) -> None:
    with pytest.raises(ValueError, match=r"cycles \[2\]"):
        compute_smv({1: 10.0, 2: bad})
