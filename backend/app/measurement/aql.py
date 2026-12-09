"""AQL batch inspection: ISO 2859-1 (ANSI/ASQ Z1.4), single sampling, normal inspection, level II.

This is how buyers' QA accepts or rejects a lot. The lot size gives a code letter, the letter a
sample size, and the AQL (acceptable quality limit, in % defective) gives Ac and Re: accept the
lot with Ac defective pieces or fewer, reject it at Re or more. Majors and minors are judged
separately (apparel usually uses 2.5 for major and 4.0 for minor).

Where the standard's table shows an arrow, the plan above or below is used, with its own sample
size; if that sample is bigger than the lot, every piece is checked.

A measured garment is classed by its worst point:
- within tolerance                                  -> no defect
- out of tolerance by up to `minor_band` x tolerance -> minor (default: half a tolerance more)
- further out                                       -> major
An inspector can add a visual defect (minor or major) seen while the garment is on the mat.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Literal

# Lot size upper bounds -> code letter (general inspection level II).
_LETTERS: list[tuple[int, str]] = [
    (8, "A"),
    (15, "B"),
    (25, "C"),
    (50, "D"),
    (90, "E"),
    (150, "F"),
    (280, "G"),
    (500, "H"),
    (1200, "J"),
    (3200, "K"),
    (10000, "L"),
    (35000, "M"),
    (150000, "N"),
    (500000, "P"),
]
_LAST_LETTER = "Q"
ORDER = "ABCDEFGHJKLMNPQ"
SAMPLE = dict(zip(ORDER, (2, 3, 5, 8, 13, 20, 32, 50, 80, 125, 200, 315, 500, 800, 1250), strict=True))

# Acceptance numbers along the table's diagonal: once an AQL column reaches Ac=0, each next letter
# takes the next value here. Between Ac=0 and Ac=1 the table has an up arrow then a down arrow.
_AC_STEPS = (1, 2, 3, 5, 7, 10, 14, 21)
# The letter where each AQL column first has Ac=0 / Re=1.
_FIRST_ZERO = {"1.0": "E", "1.5": "D", "2.5": "C", "4.0": "B", "6.5": "A"}
AQLS: tuple[str, ...] = tuple(_FIRST_ZERO)
UP, DOWN = "up", "down"


def _cell(aql: str, letter: str) -> tuple[int, int] | str:
    """The raw table cell: (Ac, Re) or an arrow."""
    z = ORDER.index(_FIRST_ZERO[aql])
    i = ORDER.index(letter)
    if i < z:
        return DOWN
    if i == z:
        return (0, 1)
    if i == z + 1:
        return UP
    if i == z + 2:
        return DOWN
    k = i - (z + 3)
    if k < len(_AC_STEPS):
        ac = _AC_STEPS[k]
        return (ac, ac + 1)
    return UP  # past Ac=21 the table points back up to the 21/22 plan


def code_letter(lot_size: int) -> str:
    for top, letter in _LETTERS:
        if lot_size <= top:
            return letter
    return _LAST_LETTER


@dataclass(frozen=True)
class Plan:
    aql: str
    letter: str  # the letter whose plan is used, after following arrows
    sample_size: int
    accept: int  # Ac
    reject: int  # Re


def plan_for(lot_size: int, aql: str) -> Plan:
    if aql not in _FIRST_ZERO:
        raise ValueError(f"AQL must be one of {', '.join(AQLS)}")
    if lot_size < 2:
        raise ValueError("lot size must be at least 2")
    letter = code_letter(lot_size)
    i = ORDER.index(letter)
    cell = _cell(aql, ORDER[i])
    while isinstance(cell, str):
        i += 1 if cell == DOWN else -1
        cell = _cell(aql, ORDER[i])
    ac, re_ = cell
    return Plan(aql=aql, letter=ORDER[i], sample_size=SAMPLE[ORDER[i]], accept=ac, reject=re_)


Severity = Literal["none", "minor", "major"]


def classify(measurements: list[dict], minor_band: float = 0.5, visual: Severity = "none") -> Severity:
    """Worst defect on one garment. `measurements` rows have value_cm, spec_cm, tolerance_cm, result."""
    worst: Severity = visual if visual in ("minor", "major") else "none"
    for m in measurements:
        if m.get("result") != "fail" or m.get("value_cm") is None:
            continue
        over = abs(m["value_cm"] - m["spec_cm"]) - m["tolerance_cm"]
        sev: Severity = "minor" if over <= minor_band * m["tolerance_cm"] else "major"
        if sev == "major":
            return "major"
        worst = "minor"
    return worst


Verdict = Literal["continue", "accept", "reject"]


@dataclass
class Status:
    lot_size: int
    sample_size: int  # pieces to inspect (the bigger of the two plans, capped at the lot)
    inspected: int
    major: dict
    minor: dict
    verdict: Verdict
    more_to_check: int
    message: str

    def to_dict(self) -> dict:
        return asdict(self)


def judge(
    lot_size: int, inspected: int, majors: int, minors: int, aql_major: str = "2.5", aql_minor: str = "4.0"
) -> Status:
    """Where a lot stands after `inspected` pieces. Rejects as soon as either count reaches Re."""
    pm, pn = plan_for(lot_size, aql_major), plan_for(lot_size, aql_minor)
    n = min(max(pm.sample_size, pn.sample_size), lot_size)
    # With a capped sample (whole lot checked), the acceptance numbers still apply.
    major = {"aql": aql_major, "accept": pm.accept, "reject": pm.reject, "found": majors, "letter": pm.letter}
    minor = {"aql": aql_minor, "accept": pn.accept, "reject": pn.reject, "found": minors, "letter": pn.letter}
    if majors >= pm.reject or minors >= pn.reject:
        which = "major" if majors >= pm.reject else "minor"
        found = majors if which == "major" else minors
        lim = pm.reject if which == "major" else pn.reject
        verdict: Verdict = "reject"
        msg = f"Reject: {found} {which} defect(s) reached the reject number {lim} after {inspected} of {n} pieces."
    elif inspected >= n:
        verdict = "accept"
        msg = (
            f"Accept: {majors} major (accept up to {pm.accept}) and {minors} minor (up to {pn.accept}) "
            f"in {inspected} pieces."
        )
    else:
        verdict = "continue"
        msg = (
            f"Check {n - inspected} more piece(s): {inspected} of {n} done, {majors} major "
            f"(reject at {pm.reject}), {minors} minor (reject at {pn.reject})."
        )
    return Status(
        lot_size=lot_size,
        sample_size=n,
        inspected=inspected,
        major=major,
        minor=minor,
        verdict=verdict,
        more_to_check=max(0, n - inspected) if verdict == "continue" else 0,
        message=msg,
    )
