# Workflows that work across modules

A manager describes these in plain words on the Workflows page. Each one joins data from more than
one module, so no single screen could do it alone. The seed has all four as drafts
(`wf-example-*`): test, replay and turn them on without a Gemini key.

| Ask | Trigger | Tool | Code |
|---|---|---|---|
| "When a piece fails, find out why and tell the supervisor" | `inspection.completed` | `find_cause` | `app/insights/causes.py` |
| "If a line stays under 80% of target for 2 hours, draft a new line plan for me to approve" | `output.logged` + `output_vs_target < 80`, `hours: 2` | `rebalance_line` (approval) | `app/insights/output.py`, `rebalance.py` |
| "Every morning, warn the merchandiser about orders that will miss their date" | schedule | `check_shipments` | `app/insights/shipment.py` |
| "When a line starts a new style, schedule a time study of each step within 2 days" | `style.started` | `schedule_time_studies` (`days`) | `app/insights/study_tasks.py` |
| Any of them: "would it have fired last month?" | — | `POST /workflows/{id}/replay` | `app/workflows/dry_run.py` |

## 1. Find the cause (quality → time study → line plan → maintenance)

For the step with most failed pieces that day (or the one asked about), `find_causes` collects:

- **quality**: failed pieces traced to that step, and their defect types;
- **time study**: the latest study of the step on that line (last 30 days). Pace = standard time ÷
  observed time. Faster than 115% of standard means **rushing**; slower than 85% means
  **struggling**. Cycle times varying more than 15% means **uneven method**. With no study, it
  says to do one;
- **line plan**: the step's station load in the approved plan. Over 95% means **overloaded**. A
  measured SMV 10% or more above the plan's means **the plan underestimates the step**;
- **maintenance**: open maintenance tickets for that step on that line.

Each cause has a score, a reason with the numbers behind it, and a next step, e.g. *"Collar attach
is done 29% faster than its standard. Retrain on the standard method and hold the pace to 0.74 min a
piece."* The dashboard shows the same thing under **Why the defects?** for any line with failed
pieces. API: `GET /insights/causes?line_id=&date=&operation_id=`.

## 2. Re-plan a line that falls behind

Supervisors record the pieces each line finishes each hour (**Production** page, `POST /output`).
Each record raises `output.logged`. `output_vs_target` is the average of the last `hours` recorded
hours as a percent of the approved plan's target, and it is only worked out when every hour in that
window has a count. The workflow fires once when the line *crosses* under the limit, not again each
hour it stays there.

`rebalance_line` re-runs the line planner (OR-Tools) with the same workers and target. Each step
uses its **measured** SMV from a recent time study on that line where there is one, and the
standard SMV otherwise. It saves the plan as a draft and asks a manager to approve it (kind
`line_plan`). Approving the request approves the plan; rejecting it rejects the draft. It drafts at
most one plan per line per day.

## 3. Shipment risk

For each open order: good pieces done = `good_pieces_before` + pieces counted since `start_date` ×
the final-check pass rate. The pass rate comes from the last 3 days with batches; when that is
below the 7 days before it, the trend is **falling**, and the forecast uses the recent rate instead
of the average. Pieces a day = average of the last 5 counted working days, or the plan's rate × 8 h
when nothing is counted yet. The projected finish (working days, Mon–Sat) against the due date
gives `late`, `tight` (one day or less to spare) or `on_track`. `check_shipments` messages the
merchandiser once per order and risk level, with the numbers. API: `GET /orders/forecast`.

Seed: ORD-7781 would make its date at last month's 99% pass rate, but at the last 3 days' 91% it is late or tight
(depending on the weekday).

## 4. Time studies for a new style

`PUT /lines/{id}/style` (managers, engineers; **Production** page) switches a line and raises
`style.started`. `schedule_time_studies` creates one `time_study_tasks` entry per step not studied on
that line in the last 30 days, due `days` working days later, and tells the engineer. Saving a time
study of that step on that line closes its task.

## 5. Replay a rule over history

**Replay last 30 days** on the Workflows page (`POST /workflows/{id}/replay {days: 1–90}`) runs the
dry run on each day: *"Over 30 days it would have fired 4 times on 4 days. Busiest day: …"*, with
each firing's time, line and reason. Nothing is sent or changed; the replay is audited
(`workflow.replayed`). The seed has 30 days of history (checks, batches, hourly output) so a rule can
be tried before it is switched on.

## Safety

Same rules as every workflow. The agent only gets the tools the workflow lists. Re-planning always
waits for a manager. Each tool is idempotent per workflow and day, so a retried run sends nothing
twice. Every tool call is in the audit log.

## Conditions added in the last round

| Ask | Condition | How it is worked out |
|---|---|---|
| "If the same defect from the same step shows up on 3 pieces in a row, alert maintenance" | `repeat_defect >= 3` on `inspection.completed` | failed pieces in order; a pass in between does not break the run; the defect type and step must match (`app/workflows/dry_run.py: repeat_run`) |
| "If Line 1's defect rate over the last 2 hours goes above 4%" | `defect_rate > 4`, `hours: 2` | inspections in the window ending at the event (`_window_rates`); without `hours` it is the whole day so far |

Both work in replay ("would it have fired yesterday?") the same way as live.
