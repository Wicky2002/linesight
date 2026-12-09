"""Cross-module insights: answers that need more than one module's data.

- causes:      why a step makes defects (quality -> time study -> line plan -> tickets)
- output:      hourly piece counts against the approved plan's target
- shipment:    will each order make its due date at today's output and pass-rate trend?
- study_tasks: time studies to do when a line starts a new style
"""

from __future__ import annotations

from datetime import date, timedelta

# Factory working days: Monday to Saturday.
WORKDAYS = {0, 1, 2, 3, 4, 5}


def add_working_days(start: date, n: int) -> date:
    """The working day `n` working days after `start` (n=0 is `start` itself, moved to a working day)."""
    d = start
    while d.weekday() not in WORKDAYS:
        d += timedelta(days=1)
    while n > 0:
        d += timedelta(days=1)
        if d.weekday() in WORKDAYS:
            n -= 1
    return d


def working_days_between(start: date, end: date) -> int:
    """Working days after `start` up to and including `end` (negative if `end` is earlier)."""
    sign = 1 if end >= start else -1
    a, b = (start, end) if sign == 1 else (end, start)
    count = sum(1 for i in range(1, (b - a).days + 1) if (a + timedelta(days=i)).weekday() in WORKDAYS)
    return sign * count
