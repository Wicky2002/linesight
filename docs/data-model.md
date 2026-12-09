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
| role | string | `manager` · `supervisor` · `quality_inspector` · `merchandiser` · `maintenance` |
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
| date | string | day the run looked at |
| fired_count | int | |
| result | map | dry run: `{fired[], summary, report, events_checked}` |
| status | string | `done` · `waiting_approval` · `failed` |

### approvals (#14, #22)
| field | type | notes |
|---|---|---|
| kind | string | the tool, e.g. `hold_batch` |
| target | string | e.g. batch id |
| summary | string | one line for the approver |
| requested_by | string | `agent:<name>` or user id |
| workflow_run_id | string \| null | |
| status | string | `pending` · `approved` · `rejected` |
| decided_by, decided_at | string \| null | |

### audit_log (#17)
Append-only. Write it with `app.audit.record()`.

| field | type | notes |
|---|---|---|
| actor | string | user id, `ai:<module>` or `agent:<name>` |
| action | string | dotted verb: `quality.check`, `workflow.drafted`, `workflow.tested`, … |
| target | string | document id |
| details | map | small, no images |
| created_at | string | |
