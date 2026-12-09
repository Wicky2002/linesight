"""Standard minute value (SMV) from timed cycles (issue #2).

Pure functions, no Gemini or database calls, so the maths is easy to test and reuse
(the API, the accuracy script and voice review all call `compute_smv`).

    observed time = mean of the accepted cycles
    basic time    = observed time × rating            (rating 1.10 means 110 %)
    SMV           = basic time × (1 + allowance)      (allowance 0.15 means 15 %)

A cycle is "unusual" when it is more than `max_deviation` away from the median, or
outside the Tukey fences (Q1 − 1.5 × IQR, Q3 + 1.5 × IQR) and at least
`MIN_IQR_DEVIATION` away from the median. The floor stops a tight sample (say seven
cycles of 15.0 s, which makes the IQR zero) from flagging a 15.1 s cycle.

Unusual cycles are only flagged: an engineer decides whether to exclude them, by index.
Flags and `median_cycle_s` are worked out over every timed cycle, so excluding one cycle
does not make the others jump in and out of the flagged list.

SMV is rounded half up to 2 decimals, the way costing sheets do it.
"""

from __future__ import annotations

import math
import statistics
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

DEFAULT_RATING = 1.0
DEFAULT_ALLOWANCE = 0.15
DEFAULT_MAX_DEVIATION = 0.25
DEFAULT_IQR_FACTOR = 1.5
# An IQR outlier must also be at least this far from the median to be flagged.
MIN_IQR_DEVIATION = 0.10

# Below these counts the statistic says more about the sample size than about the cycle.
MIN_CYCLES_FOR_MEDIAN_FLAG = 3
MIN_CYCLES_FOR_IQR_FLAG = 4

SMV_DECIMALS = 2


class NoAcceptedCyclesError(ValueError):
    """There are no cycles left to time (none were found, or all were excluded)."""


@dataclass(frozen=True)
class CycleFlag:
    index: int
    kind: Literal["slow", "fast"]
    reason: str


@dataclass(frozen=True)
class SmvResult:
    rating: float
    allowance: float
    accepted: tuple[int, ...]
    excluded: tuple[int, ...]
    median_cycle_s: float  # over every timed cycle, the median the flags compare with
    observed_s: float
    observed_min: float
    basic_min: float
    smv: float  # minutes, rounded to SMV_DECIMALS
    flags: tuple[CycleFlag, ...]


def flag_unusual_cycles(
    durations: Mapping[int, float],
    max_deviation: float = DEFAULT_MAX_DEVIATION,
    iqr_factor: float = DEFAULT_IQR_FACTOR,
) -> tuple[CycleFlag, ...]:
    """Flag cycles far from the median or outside the IQR fences, in index order."""
    _check_positive(max_deviation=max_deviation, iqr_factor=iqr_factor)
    _check_durations(durations)
    if len(durations) < MIN_CYCLES_FOR_MEDIAN_FLAG:
        return ()

    values = list(durations.values())
    median = statistics.median(values)
    fences: tuple[float, float] | None = None
    if len(values) >= MIN_CYCLES_FOR_IQR_FLAG:
        q1, _, q3 = statistics.quantiles(values, n=4, method="inclusive")
        spread = iqr_factor * (q3 - q1)
        fences = (q1 - spread, q3 + spread)

    flags = []
    for index in sorted(durations):
        seconds = durations[index]
        deviation = (seconds - median) / median
        far_from_median = abs(deviation) > max_deviation
        outside_fences = (
            fences is not None and not fences[0] <= seconds <= fences[1] and abs(deviation) >= MIN_IQR_DEVIATION
        )
        if not (far_from_median or outside_fences):
            continue
        kind: Literal["slow", "fast"] = "slow" if seconds > median else "fast"
        word = "slower" if kind == "slow" else "faster"
        reason = f"Cycle {index} is {abs(deviation):.0%} {word} than the median ({seconds:.1f}s vs {median:.1f}s)"
        flags.append(CycleFlag(index=index, kind=kind, reason=reason))
    return tuple(flags)


def compute_smv(
    durations: Mapping[int, float],
    rating: float = DEFAULT_RATING,
    allowance: float = DEFAULT_ALLOWANCE,
    exclude: Collection[int] = (),
    max_deviation: float = DEFAULT_MAX_DEVIATION,
    iqr_factor: float = DEFAULT_IQR_FACTOR,
) -> SmvResult:
    """SMV in minutes from `{cycle index: duration in seconds}`.

    Raises NoAcceptedCyclesError when there is nothing left to time, and ValueError for
    impossible inputs (non-positive durations or rating, negative allowance, unknown index).
    """
    _check_positive(rating=rating)
    if not (math.isfinite(allowance) and allowance >= 0):
        raise ValueError("allowance must be 0 or more (0.15 = 15 %)")
    _check_durations(durations)
    unknown = sorted(set(exclude) - set(durations))
    if unknown:
        raise ValueError(f"Cannot exclude cycles that do not exist: {unknown}")

    excluded = frozenset(exclude)
    accepted = tuple(i for i in sorted(durations) if i not in excluded)
    if not accepted:
        raise NoAcceptedCyclesError(
            "No cycles to time: none were found" if not durations else "No cycles to time: all were excluded"
        )

    accepted_seconds = [durations[i] for i in accepted]
    observed_s = statistics.fmean(accepted_seconds)
    observed_min = observed_s / 60
    basic_min = observed_min * rating
    return SmvResult(
        rating=rating,
        allowance=allowance,
        accepted=accepted,
        excluded=tuple(sorted(excluded)),
        median_cycle_s=statistics.median(durations.values()),
        observed_s=observed_s,
        observed_min=observed_min,
        basic_min=basic_min,
        smv=_round_half_up(basic_min * (1 + allowance)),
        flags=flag_unusual_cycles(durations, max_deviation=max_deviation, iqr_factor=iqr_factor),
    )


def _round_half_up(value: float) -> float:
    # Via str() so 0.625 rounds to 0.63, not to the 0.62 its binary float would give.
    step = Decimal(1).scaleb(-SMV_DECIMALS)
    return float(Decimal(str(value)).quantize(step, rounding=ROUND_HALF_UP))


def _check_positive(**values: float) -> None:
    for name, value in values.items():
        if not (math.isfinite(value) and value > 0):
            raise ValueError(f"{name} must be a number greater than 0")


def _check_durations(durations: Mapping[int, float]) -> None:
    bad = sorted(i for i, seconds in durations.items() if not (math.isfinite(seconds) and seconds > 0))
    if bad:
        raise ValueError(f"Cycle durations must be greater than 0 seconds (cycles {bad})")
