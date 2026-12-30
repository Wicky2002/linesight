# Data model (Firestore)

> Owner: #11. Every module reads and writes through `backend/app/db.py` (`get_store()`), never the Firestore client directly. Add a field here when you add it in code.

## Conventions

- **IDs**: every document stores its own `id` too. Seed data uses readable fixed IDs (`ST-1042`, `L1`, `B-102`). New documents get `<prefix>_<12 hex>` (`in_…`, `wf_…`, `run_…`, `audit_…`).
- **Times**: `created_at` is an ISO-8601 string in UTC (`2026-12-07T02:30:00+00:00`), so it sorts as text. `date` is the factory day in Sri Lanka time, `YYYY-MM-DD`. Query by `date`, then sort by `created_at` in Python. That avoids needing composite indexes.
- **Writes** go through the backend only (Admin SDK). The web app reads, as `firestore.rules` allows.
- **No worker tracking**: nothing stores an individual operator's performance. Lines and operations, yes. People, no.
- **Photos and videos are not kept.** Only the AI's verdict is saved.
- **Offline**: with `DB_BACKEND=memory` (or no `FIREBASE_PROJECT_ID`) the API runs on an in-memory copy of the seed data. Tests always use it.

## Seed

`python backend/scripts/seed.py` writes one style (`ST-1042`, men's polo), two lines (`L1`, `L2`), six users and **yesterday's** production. Run it again each day so "yesterday" has data. It overwrites the same IDs and deletes nothing. `--dry-run` prints counts only.

`python backend/scripts/demo_seam.py` adds one more style, `ST-3001` (a denim seam close-up), with its operation `op-31` and a trained anomaly model. It is separate from the seed, needs the StitchingNet photos to train, and has no size chart, so final measurement refuses it.

Yesterday in the seed: Line 1 has 36 inspections with 3 fails, so its defect rate goes above 3% mid-morning. Line 2 has 1 fail late in the day and stays under 3%. Batch `B-102` fails final measurement. There is one pending approval to hold it.

## Collections

### users
| field | type | notes |
|---|---|---|
| id | string | Firebase Auth uid in production (#12); `u-manager`, `u-sup-l1`, … in the seed |
| name | string | |
| email | string | |
| role | string | sign-in roles: `admin` · `manager` · `engineer` · `inspector`; alert-only roles: `supervisor` · `merchandiser` · `maintenance`. Mirrors the `role` custom claim |
| line_id | string \| null | supervisors only |
| created_at | string | |

### lines
| field | type | notes |
|---|---|---|
| id | string | `L1` |
| name | string | `Line 1` |
| supervisor_id | string | → users |
| workers | int | head count, not names |
| current_style_id | string | → styles |

### styles
| field | type | notes |
|---|---|---|
| id | string | `ST-1042` |
| name, buyer | string | |
| merchandiser_id | string | → users |
| sizes | string[] | |
| size_chart | map | `{size: {point_of_measure: cm}}`, e.g. `{"M": {"chest_width": 54.0}}` |
| tolerance_cm | number | ± allowed on every point |
| batch_pass_threshold | number | share of pieces that must pass (0.9) |
| golden_sample_image | string \| null | storage path, when we keep one |

### operations
| field | type | notes |
|---|---|---|
| id | string | `op-02` |
| style_id | string | → styles |
| sequence | int | order on the line |
| name | string | `Collar attach` |
| machine | string | `single needle`, `overlock`, `flatlock` |
| smv | number | standard minute value. A time study does not overwrite it: the engineer reviews the study's SMV and uses it in line planning |

### time_studies (#1, #2, #4)
Written by `POST /time-study`, updated by `PATCH /time-study/{id}`. The video itself is never stored.

| field | type | notes |
|---|---|---|
| style_id, operation_id, line_id | string | |
| operation | string | operation name, for display |
| date, created_at, updated_at | string | |
| by | string | → users; the engineer who ran it |
| fps | number | Gemini sampling rate used |
| video_seconds | number | clip length |
| cycles | array | `{index, start_s, end_s, duration_s, complete, flag, flag_reason, excluded, elements[]}` |
| cycles[].flag | string \| null | `slow` · `fast`: more than 25 % from the median or outside 1.5 × IQR |
| cycles[].elements | array | `{name, start_s, end_s, duration_s}`; name is `Pick up` · `Align` · `Sew` · `Aside` · `Other` |
| excluded_cycles | int[] | cycle indexes left out of the SMV |
| median_cycle_s | number | over every timed cycle |
| observed_min, basic_min | number | mean of the kept cycles; × rating |
| rating, allowance | number | rating 1.10 = 110 %, allowance 0.15 = 15 % |
| smv | number \| null | minutes, 2 decimals; null when no cycle is left to time |
| flags | string[] | one plain sentence per unusual cycle |
| check_by_hand | bool | true when Gemini's answer needs a person, or there is no SMV |
| reasons | string[] | why a person should check |
| ai_check_by_hand, ai_reasons | bool, string[] | Gemini's part of the above, kept so a PATCH can recompute |
| confidence, notes, model, elapsed_s | | from Gemini |
| video_deleted | bool | must be true once timing is done |

### line_plans (#3, #4)
Written by `POST /line-plan` as a draft; managers decide with `POST /line-plan/{id}/decision`.
The latest approved plan for a line and style is the "before" of the next plan, when it still fits.

| field | type | notes |
|---|---|---|
| style_id, line_id, date, created_at | string | |
| by | string | → users |
| workers, total_smv | number | |
| operations | array | `{id, name, smv, machine}` as planned |
| before, after | map | `{assignments[], bottleneck_station, bottleneck_operation_id, cycle_time_min, efficiency, pieces_per_hour}` |
| before_source | string | `given` (the latest approved plan) · `simple` (jobs split in order) |
| moved_operation_ids | string[] | operations that change station |
| target_per_hour | int \| null | |
| meets_target | bool \| null | |
| assignments | array | the new plan: `{station, operation_ids[], workers, smv, load_min}`. Several workers share jobs on one machine type only |
| bottleneck_operation_id | string | the new plan's |
| pieces_per_hour | int | whole pieces the new plan makes an hour (59.6 → 59) |
| explanation | string | Gemini's plain-language reason (a template when Gemini is unavailable) |
| model, solver, optimal | | `model` is null when the template wrote the explanation |
| status | string | `draft` → `approved` · `rejected`; an approved plan becomes `replaced` when a newer one for the same line and style is approved |
| decided_by, decided_at, note | string | |
| replaced_by | string | → line_plans |

### inspections (#6)
Written by `POST /quality/check`. The seed writes yesterday's.

| field | type | notes |
|---|---|---|
| style_id, line_id, date | string | |
| result | string | `pass` · `fail` · `check_by_hand` |
| defects | array | `{type, description, box_2d, severity, likely_operation_id, confidence}` |
| defects[].type | string | `skipped_stitches` · `wrinkled_seam` · `crooked_pocket` · `loose_threads` · `stain` · `other` |
| defects[].box_2d | int[4] | `[ymin, xmin, ymax, xmax]` on the piece photo, 0–1000 |
| defects[].severity | string | `minor` (still passes) · `major` · `critical` |
| likely_operation_id | string \| null | → operations; the step to fix |
| confidence | number | 0–1 |
| check_by_hand | bool | |
| reasons | string[] | why a person should look |
| image_quality | map | `{readable, sharpness, brightness, ok}` from the local OpenCV check |
| inspector_id | string | → users |
| source | string | `ai` · `seed` · `manual` · `voice` · `offline` |
| screened_by | string | `anomaly` (the style's anomaly model said normal, Gemini skipped) · `gemini` · `anomaly+gemini` |
| anomaly | map | `{score, threshold, flagged, heatmap (flat, rows×cols), grid:[rows, cols], box_2d}` from the style's anomaly model |
| gemini | map | Gemini's own answer, kept apart so the two can be scored: `{result, defect_types}` |
| gemini_zoomed_to | int[4] \| null | the flagged region (0–1000) sent to Gemini at full resolution |
| review | map | the inspector's correction: `{agree, true_result, true_defects, note, by, at}`; feeds `GET /quality/scores` |

### anomaly_models
One per style and view (`<style_id>:<view>`). Trained from good photos only (`POST /quality/models`).
| field | type | notes |
|---|---|---|
| style_id, view | string | |
| bank | number[] | the coreset of normalised patch features, flat (Firestore has no nested arrays) |
| dims, mean, std, threshold, patch, stride, size | number(s) | how to rebuild the features; threshold = 1.25 × the worst held-out good score |
| detail | map \| missing | the sharper second check: its own bank, mean, std, threshold, size, patch, stride, block. Missing on models trained before 23 Dec 2026, which still work |
| network | map \| missing | the server-only third check: `features` (which network file), mean, std, directions and bank as base64 half-precision text, dims, threshold. Not sent to tablets; missing on older models, which still work |
| trained_on, created_at, by | | |

### batches (#9)
| field | type | notes |
|---|---|---|
| id | string | `B-102` |
| style_id, line_id, size, date | string | |
| pieces_measured, pieces_passed | int | |
| pieces_check_by_hand | int | garments the camera could not measure (count as not passed) |
| sample_size | int | garments measured before the batch gets a status (style `batch_sample_size`, default 5) |
| pass_rate | number | 0–1 |
| failed_points | array | `{point, spec_cm, tolerance_cm, worst_cm}`: the worst garment per point |
| status | string | `measuring` (sample not complete) · `pass` · `fail` (below the style's `batch_pass_threshold`, or the AQL plan rejects the lot) |
| lot | int \| null | lot size when the batch is judged by ISO 2859-1 AQL (level II, single, normal); fixed once measuring starts |
| aql | map | `{letter, sample_size, major:{aql, accept, reject}, minor:{…}, verdict, more_to_check, message}` |
| majors, minors | int | garments with a major / minor fault (out by more than half the tolerance, or a visual defect = major) |
| ship_decision | string | `ship` · `hold` · `pending`; `decided_by`, `decided_at`, `decision_note` once decided |
| measured_at, created_at | string | |

### measurements (#9)
One garment photo on the mat. The photo itself is not stored.
| field | type | notes |
|---|---|---|
| id | string | `ms_…` |
| batch_id, style_id, line_id, size, date | string | |
| result | string | `pass` · `fail` · `check_by_hand` |
| measurements | array | `{point, value_cm, spec_cm, tolerance_cm, diff_cm, result, confidence, points, uncertainty_cm, snapped, gemini_cm, too_close, answers_cm}`; `points` = two `[y, x]` on 0–1000 of the corrected mat image. `uncertainty_cm` is U at k=2; `too_close` = value ± U crosses a limit, so it is checked by hand |
| severity | string | `none` · `minor` · `major` (for AQL) |
| visual_defect | bool | the inspector ticked a visual fault |
| markers_found, mat_quality, scale_px_per_cm | number | from the ArUco mat correction |
| check_by_hand, reasons | bool, array | why it needs a person |
| model, inspector_id, created_at | string | |

### workflows (#13)
| field | type | notes |
|---|---|---|
| request | string | what the manager typed |
| workflow | map | the workflow JSON (below) |
| summary | string | plain lines shown for review |
| warnings | string[] | |
| status | string | `draft` → `active` · `paused` (#14, #22) |
| created_by | string | → users |
| created_at, updated_at | string | |
| activated_at | string | last switched on; a scheduled workflow first runs after this (#16) |
| last_scheduled_slot | string | the scheduled run already done, e.g. `2026-12-09T08:00+05:30` (#16) |
| failed_slot, failed_tries | string, int | a scheduled run that raised, and how often (3 tries at most) |

Workflow JSON (`backend/app/workflows/schema.py` is the source of truth):

```json
{
  "name": "Defect rate alert",
  "description": "Alerts the line supervisor when the defect rate passes 3%.",
  "trigger": {"type": "event", "event": "inspection.completed"},
  "reads": ["inspections"],
  "conditions": [{"metric": "defect_rate", "op": ">", "value": 3, "line_id": null}],
  "match": "all",
  "actions": [{"tool": "send_alert", "to_role": "supervisor", "channel": "chat"}],
  "needs_approval": false
}
```

- trigger: `schedule` (`time` HH:MM, `days`) or `event` (`inspection.completed`, `batch.measured`,
  `output.logged`, `style.started`)
- metrics: `defect_rate` (%), `batch_pass_rate` (%), `batch_status` (`pass`/`fail`/`check_by_hand`),
  `output_vs_target` (% of the plan's target, averaged over `hours` 1–8)
- tools: `send_report`, `send_alert`, `create_ticket`, `send_email`*, `hold_batch`*, `find_cause`,
  `rebalance_line`*, `check_shipments`, `schedule_time_studies` (`days` 1–14)
  (* means it always needs approval). See [manager-workflows.md](manager-workflows.md).

### workflow_runs (#13, #14)
| field | type | notes |
|---|---|---|
| workflow_id | string | → workflows |
| mode | string | `dry_run` · `live` |
| engine | string | live: `adk` · `direct` |
| date | string | day the run looked at |
| run_date | string | live: day it ran (run limit counts these) |
| trigger_id | string \| null | live, event-triggered: the inspection or batch id |
| fired_count | int | |
| fired | array | live: `{at, line_id, reason, trigger_id}` |
| result | map | dry run: `{fired[], summary, report, events_checked}` |
| status | string | `done` · `waiting_approval` · `stopped_limit` · `blocked_limit` · `nothing_fired` |
| messages_sent, message_ids, approval_ids | | live |
| tool_calls | array | live: `{tool, args, status}` in order |
| stopped_reason, engine_error | string \| null | why it stopped; why ADK fell back to the plain executor |
| by | string \| null | uid of the manager who ran it (or the inspector whose check triggered it) |

### approvals (#14, #22)
Decided with `POST /approvals/{id}/decide` (managers). Approving carries the action out. The decision claims the approval in a transaction (`pending` → `deciding`), so a double-click carries it out once.

The id is `ap_<hash(workflow_id, date, kind, target)>`, so re-running a workflow finds the approval it already asked for (pending or decided) instead of making another. `target` is cleaned up first (`batch B-102` → `B-102`).

| field | type | notes |
|---|---|---|
| kind | string | `hold_batch` · `send_email` · `move_workers` |
| target | string | e.g. batch id (cleaned up to the real id) |
| summary | string | one line for the approver |
| details | map | `send_email`: `{to_role, message, line_id}` |
| requested_by | string | `agent:<name>` or user id |
| workflow_id, workflow_run_id | string \| null | the run that first asked |
| date | string | data day it is about |
| status | string | `pending` · `deciding` (for a moment) · `approved` · `rejected` |
| decided_by, decided_at, note | string \| null | |
| outcome | map | what approving did, e.g. `{batch, ship_decision}` or `{emails_queued}` |

### messages (#14, delivered by #16)
Written by the workflow agent's `send_alert` tool (and by approved `send_email`). The alerts module sends `queued` ones by Google Chat or Gmail and sets `status`.

Agent messages have id `msg_<hash(workflow_id, date, user, line_id, what fired)>`: one per person per line per triggering inspection/batch, so manual re-runs and event runs never send the same alert twice.

| field | type | notes |
|---|---|---|
| to_user_id, to_name, to_role | string | one document per person |
| channel | string | `chat` · `email` |
| body | string | ≤ 500 characters |
| line_id | string \| null | |
| date | string | data day it is about (agent messages) |
| run_id, workflow_id, approval_id | string \| null | where it came from |
| status | string | `queued` → `sending` → `sent` · `failed` (see [alerts.md](alerts.md)) |
| attempts | int | tries so far, at most 3 |
| error | string \| null | why the last try failed |
| sent_at, sent_to | string | when, and the email address it went to (email only) |
| claimed_at | string | when a run started sending it |
| retry_after | string | not tried again before this |
| created_at | string | |

### tickets (#15)
Opened by the inspector helper when pieces fail twice at the same step on one line in a day.
One open ticket per step and line; more fails join it. Closed with `POST /tickets/{id}/close`.

| field | type | notes |
|---|---|---|
| line_id, operation_id | string | id is `tk-<date>-<line>-<operation>-<n>` |
| operation, machine | string | for display |
| defect_type | string | the most common defect at that step |
| inspection_ids | string[] | → inspections that failed there |
| date | string | factory day |
| status | string | `open` → `closed` |
| opened_by, run_id | string | the helper and the coordinator run |
| closed_by, closed_at, note | string | |
| created_at, updated_at | string | |

### buyer_updates (#15)
Drafted by the merchandiser helper; never sent by LineSight. The merchandiser checks it,
sends it from their own mailbox and marks it sent (`POST /buyer-updates/{id}/sent`).

| field | type | notes |
|---|---|---|
| style_id, buyer, merchandiser_id | string | id is `bu-<style>-<date>`: one per style and day |
| date | string | the day it covers |
| subject, body | string | |
| status | string | `draft` → `sent` (by a person) |
| gmail_draft | bool | also saved in the Gmail account's Drafts folder |
| drafted_by, sent_by, sent_at, created_at, updated_at | string | |

### output_logs
Pieces a line finished in one hour, recorded by its supervisor (`POST /output`). Id
`out-<line>-<date>-<hour>`: recording the hour again replaces it.

| field | type | notes |
|---|---|---|
| line_id, style_id, date | string | |
| hour | int | 8 = 08:00–08:59 (shift hours 6–22) |
| pieces | int | |
| by, created_at, updated_at | string | |

### orders
A buyer order the shipment-risk forecast watches (`POST /orders`, merchandisers and managers).

| field | type | notes |
|---|---|---|
| style_id, buyer | string | id is the buyer's order number |
| quantity | int | good pieces to ship |
| due_date, start_date | string | output from `start_date` on counts towards it |
| line_ids | string[] | lines making it |
| good_pieces_before | int | good pieces finished before LineSight counted |
| status | string | `open` (only open orders are forecast) |

### style_changes
One per line switching style (`PUT /lines/{id}/style`); the `style.started` event.

| field | type | notes |
|---|---|---|
| line_id, style_id, previous_style_id, date, by, created_at | string | |

### time_study_tasks
Made by the `schedule_time_studies` tool. Id `tst-<style>-<line>-<op>`: one per step, never twice.
Closed when a time study of that step on that line is saved.

| field | type | notes |
|---|---|---|
| style_id, line_id, operation_id, operation | string | |
| due_date | string | `days` working days (Mon–Sat) after the style started |
| status | string | `open` → `done` |
| assigned_role | string | `engineer` |
| time_study_id, done_at | string \| null | the study that closed it, and when |
| workflow_id, by, created_at | string | |

### audit_log (#17)
Append-only. Write it with `app.audit.record()` (alias `audit.log`). Read it with `GET /audit?limit=&action=&target=&date=` (managers).

| field | type | notes |
|---|---|---|
| actor | string | `user:<uid>`, `ai:<module>` or `agent:<name>` |
| action | string | dotted verb: `quality.check`, `workflow.drafted`, `workflow.run`, `tool.send_alert`, `approval.approved`, `workflow.limit_reached`, … |
| target | string | document id |
| details | map | small, no images |
| model | string \| null | Gemini model id for AI results |
| confidence | number \| null | AI confidence, 0–1 |
| by | string \| null | uid of the person who caused it |
| date | string | factory day |
| created_at | string | |
