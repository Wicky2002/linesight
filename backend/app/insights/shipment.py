"""Will each order make its due date? Output so far, today's pace and the pass-rate TREND.

    good so far      = good pieces before LineSight started counting (on the order)
                       + pieces counted since the order started × final-check pass rate
    good per day     = recent pieces per working day × the pass rate the trend points to
    finish           = today + ceil((quantity - good so far) / good per day) working days

The trend: the pass rate of the last 3 days with measured batches, against the 7 days before.
When it is falling, the forecast uses the recent rate, because that is what the line is doing now.
Working days are Monday to Saturday.
"""

from __future__ import annotations

import math
from datetime import date, timedelta
from typing import Any

from app.db import Doc, Store
from app.insights import add_working_days, working_days_between
from app.insights.output import day_total
from app.line_planning.service import current_plan

RECENT_DAYS = 3
BASELINE_DAYS = 7
HOURS_PER_DAY = 8
TIGHT_SLACK_DAYS = 1


def _pass_rate(batches: list[Doc]) -> float | None:
    measured = sum(b.get("pieces_measured", 0) for b in batches)
    return sum(b.get("pieces_passed", 0) for b in batches) / measured if measured else None


def pass_trend(store: Store, style_id: str, day: str) -> dict[str, Any]:
    """Final-check pass rate of the last RECENT_DAYS days that had batches vs the BASELINE_DAYS before."""
    end = date.fromisoformat(day)
    days: dict[str, list[Doc]] = {}
    for i in range(0, RECENT_DAYS + BASELINE_DAYS + 14):
        d = (end - timedelta(days=i)).isoformat()
        got = [b for b in store.query("batches", where=[("date", "==", d)]) if b.get("style_id") == style_id]
        if got:
            days[d] = got
        if len(days) >= RECENT_DAYS + BASELINE_DAYS:
            break
    ordered = sorted(days, reverse=True)
    recent = [b for d in ordered[:RECENT_DAYS] for b in days[d]]
    baseline = [b for d in ordered[RECENT_DAYS:] for b in days[d]]
    r, base = _pass_rate(recent), _pass_rate(baseline)
    direction = "flat"
    if r is not None and base is not None:
        if r < base - 0.02:
            direction = "falling"
        elif r > base + 0.02:
            direction = "rising"
    return {
        "recent": round(r, 3) if r is not None else None,
        "baseline": round(base, 3) if base is not None else None,
        "direction": direction,
        "recent_days": ordered[:RECENT_DAYS],
    }


def _daily_output(store: Store, line_ids: list[str], day: str) -> tuple[float | None, int]:
    """Average pieces per working day over the last 5 days with counts (all the order's lines)."""
    end = date.fromisoformat(day)
    totals = []
    for i in range(0, 21):
        d = end - timedelta(days=i)
        pieces = hours = 0
        for lid in line_ids:
            p, h = day_total(store, lid, d.isoformat())
            pieces += p
            hours += h
        if hours:
            totals.append(pieces)
        if len(totals) >= 5:
            break
    return (sum(totals) / len(totals), len(totals)) if totals else (None, 0)


def forecast(store: Store, order: Doc, day: str) -> dict[str, Any]:
    style_id, line_ids = order["style_id"], order.get("line_ids") or []
    trend = pass_trend(store, style_id, day)
    rate = trend["recent"] if trend["direction"] == "falling" else (trend["baseline"] or trend["recent"])
    rate = rate if rate is not None else 1.0

    start = date.fromisoformat(order.get("start_date") or day)
    counted = 0
    d = start
    while d <= date.fromisoformat(day):
        counted += sum(day_total(store, lid, d.isoformat())[0] for lid in line_ids)
        d += timedelta(days=1)
    good = int(order.get("good_pieces_before", 0) + counted * rate)

    per_day, days_seen = _daily_output(store, line_ids, day)
    source = f"average of the last {days_seen} counted days"
    if per_day is None:
        per_day = sum((current_plan(store, lid, style_id) or {}).get("pieces_per_hour") or 0 for lid in line_ids)
        per_day *= HOURS_PER_DAY
        source = f"approved line plans x {HOURS_PER_DAY} h"
    good_per_day = per_day * rate

    remaining = max(order["quantity"] - good, 0)
    due = date.fromisoformat(order["due_date"])
    today = date.fromisoformat(day)
    if remaining == 0:
        finish = today
    elif good_per_day <= 0:
        finish = None
    else:
        finish = add_working_days(today, math.ceil(remaining / good_per_day))
    slack = working_days_between(finish, due) if finish else None
    if finish is None:
        risk = "late"
    elif slack < 0:
        risk = "late"
    elif slack <= TIGHT_SLACK_DAYS:
        risk = "tight"
    else:
        risk = "on_track"

    why = (
        f"{good:,} of {order['quantity']:,} good pieces done; {per_day:,.0f} pieces a day ({source}) at a "
        f"{rate:.0%} pass rate is {good_per_day:,.0f} good pieces a day"
    )
    if trend["direction"] == "falling":
        why += (
            f" (pass rate falling: {trend['recent']:.0%} over the last {RECENT_DAYS} days vs {trend['baseline']:.0%})"
        )
    why += f". Finishes {finish.isoformat() if finish else 'never at this rate'}, due {due.isoformat()}."
    return {
        "order_id": order["id"],
        "buyer": order.get("buyer"),
        "style_id": style_id,
        "quantity": order["quantity"],
        "due_date": order["due_date"],
        "good_done": good,
        "remaining": remaining,
        "pieces_per_day": round(per_day, 1),
        "pass_rate_used": round(rate, 3),
        "trend": trend,
        "projected_finish": finish.isoformat() if finish else None,
        "slack_days": slack,
        "risk": risk,
        "why": why,
    }


def all_forecasts(store: Store, day: str, style_id: str | None = None) -> list[dict[str, Any]]:
    orders = [o for o in store.query("orders") if o.get("status", "open") == "open"]
    if style_id:
        orders = [o for o in orders if o["style_id"] == style_id]
    out = [forecast(store, o, day) for o in orders]
    rank = {"late": 0, "tight": 1, "on_track": 2}
    return sorted(out, key=lambda f: (rank[f["risk"]], f["due_date"]))
