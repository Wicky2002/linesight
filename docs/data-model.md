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
| smv | number | standard minute value (updated from time studies) |

### time_studies (#1, #2)
| field | type | notes |
|---|---|---|
| style_id, operation_id, line_id | string | |
| date, created_at | string | |
| fps | number | Gemini sampling rate used |
| cycles | array | `{index, start_s, end_s}` |
| observed_min, rating, allowance, smv | number | rating 1.10 = 110 % |
| flags | string[] | unusual cycles |
| check_by_hand | bool | |
| video_deleted | bool | must be true once timing is done |

### line_plans (#3)
| field | type | notes |
|---|---|---|
| style_id, line_id, date | string | |
| target_per_hour, pieces_per_hour | int | |
| assignments | array | `{station, operation_ids[], workers}` |
| bottleneck_operation_id | string | |
| explanation | string | Gemini's plain-language reason |
| status | string | `draft` · `approved` |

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
| source | string | `ai` · `seed` · `manual` |

### batches (#9)
| field | type | notes |
|---|---|---|
| id | string | `B-102` |
| style_id, line_id, size, date | string | |
| pieces_measured, pieces_passed | int | |
| pass_rate | number | 0–1 |
| failed_points | array | `{point, spec_cm, tolerance_cm, worst_cm}` |
| status | string | `pass` · `fail` · `check_by_hand` |
| ship_decision | string | `ship` · `hold` · `pending` |
| measured_at, created_at | string | |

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

- trigger: `schedule` (`time` HH:MM, `days`) or `event` (`inspection.completed`, `batch.measured`)
- metrics: `defect_rate` (%), `batch_pass_rate` (%), `batch_status` (`pass`/`fail`/`check_by_hand`)
- tools: `send_report`, `send_alert`, `create_ticket`, `send_email`*, `hold_batch`* (* means it always needs approval)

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
Decided with `POST /approvals/{id}/decide` (managers). Approving carries the action out.

| field | type | notes |
|---|---|---|
| kind | string | `hold_batch` · `send_email` · `move_workers` |
| target | string | e.g. batch id |
| summary | string | one line for the approver |
| details | map | `send_email`: `{to_role, message, line_id}` |
| requested_by | string | `agent:<name>` or user id |
| workflow_id, workflow_run_id | string \| null | |
| status | string | `pending` · `approved` · `rejected` |
| decided_by, decided_at, note | string \| null | |
| outcome | map | what approving did, e.g. `{batch, ship_decision}` or `{emails_queued}` |

### messages (#14, delivered by #16)
Written by the workflow agent's `send_alert` tool (and by approved `send_email`). The alerts module sends `queued` ones by Google Chat or Gmail and sets `status`.

| field | type | notes |
|---|---|---|
| to_user_id, to_name, to_role | string | one document per person |
| channel | string | `chat` · `email` |
| body | string | ≤ 500 characters |
| line_id | string \| null | |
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
