# Architecture

Gemini and ADK sit at the centre of LineSight. The phone/browser UI talks to a FastAPI backend; each factory job is a module that calls Gemini (and OR-Tools / OpenCV where needed). ADK runs manager workflows with fixed tools, an approval gate and run limits. State lives in Firestore; alerts leave through Gmail, Google Chat and Cloud Scheduler.

![LineSight architecture — Gemini and ADK at the core](architecture.svg)

## Modules

| Module | Path | AI / tools |
|---|---|---|
| Time study | `time_study` | Gemini video → cycles → SMV |
| Line planning | `line_planning` | OR-Tools balance + Gemini explanation |
| Quality | `quality` | Gemini piece vs golden sample → defects + cause step |
| Measurement | `measurement` | ArUco + OpenCV scale, Gemini points of measure → cm → spec check |
| Workflows | `workflows` | Gemini → workflow JSON → ADK coordinator + role helpers |

## Data & controls

- **Firestore:** styles, operations, studies, inspections, batches, workflows, approvals, audit log, users
- **Controls:** Firebase Auth roles, human approval, audit log, run limits, `check_by_hand` when confidence is low
- **Responsible AI:** no worker ranking; timing videos deleted after use; only accuracy we have measured (see [results.md](results.md))
