# LineSight

**An AI helper for garment factories: faster time studies, quality checks and easier work for managers.**
DevFest Sri Lanka 2026 · AI Kasthiram hackathon · Track 4: Future of Work

LineSight uses a phone camera and Google's Gemini to do three slow jobs on a garment line. It times each worker's task from a short video and works out the standard minute value (SMV). It checks pieces against a perfect sample to catch defects and trace them to the step that caused them. It measures finished garments on a printed marker mat against the buyer's size chart. Managers see everything on one dashboard and can set up their own automatic tasks just by typing what they want ("If defects go above 3%, alert the supervisor"). ADK agents run those tasks with a small, fixed set of tools, and a person approves every big change.

## Demo

Demo video: coming with [#26](https://github.com/Wicky2002/linesight/issues/26). Every number on screen comes from [docs/results.md](docs/results.md).

## Architecture

Gemini and ADK sit at the core of every module:

![LineSight architecture](docs/architecture.svg)

Full notes: [docs/architecture.md](docs/architecture.md).

## Screenshots

| | |
|---|---|
| Architecture (Gemini + ADK) | Printable ArUco measuring mat |
| ![Architecture](docs/architecture.svg) | ![ArUco mat](samples/mat/mat-preview.png) |

UI captures (dashboard, annotated measurement, workflow builder) go in [docs/screenshots/](docs/screenshots/) as the frontend screens land.

## What's inside

| Module | What it does |
|---|---|
| Time study | Gemini watches a video, times every cycle and work element → SMV with rating and allowances |
| Line planning | OR-Tools balances operations across workers; Gemini explains the result in plain words |
| Inline quality | Piece photo + golden sample → defects, where they are, and the step that likely caused them. A small anomaly model per style (trained on good photos only, runs offline on the tablet too) screens first and zooms Gemini onto anything odd; inspectors correct results, and the app scores Gemini and the model on those corrections. Hands-free: say "fail, skipped stitches at the collar" (Gemini Live) |
| Final measurement | ArUco marker mat + Gemini points of measure + OpenCV edge snapping → cm ± uncertainty → pass / fail / check by hand. Lots are judged with ISO 2859-1 AQL sampling |
| Manager workflows | Plain-language request → workflow JSON → review → ADK agent runs it, with approval for big actions. Conditions include defect rate over the last N hours and the same defect N pieces in a row |
| Production | Hourly output vs target, orders and whether they will ship on time |
| Dashboard | Line speed, bottleneck, defect rate, pass rate, items to approve |

Controls: user roles, human approval, an audit log, run limits, and "check by hand" when the AI isn't sure.

Accuracy numbers (time study, measurement, quality) go in [docs/results.md](docs/results.md) as they are measured.

## Repo layout

```
backend/    Python 3.12 · FastAPI · google-genai · google-adk · OR-Tools · OpenCV
frontend/   React + Vite + TypeScript · Firebase Auth + Firestore
docs/       architecture, results, demo script, submission, screenshots, Antigravity
samples/    test videos, photos, size charts, printable measuring mat (Git LFS)
scripts/    dev helpers (dev.ps1 for Windows, Makefile for macOS/Linux)
```

## How to run

You need **Python 3.12** (same as CI and the Dockerfile), **Node 22+**, and **Git LFS** (`git lfs install`, once).

```bash
git clone https://github.com/Wicky2002/linesight.git
cd linesight
git lfs pull

cp .env.example .env                    # add your GEMINI_API_KEY from AI Studio
cp frontend/.env.example frontend/.env  # Firebase web config (optional for hello-world)
```

**Windows (PowerShell)**

```powershell
.\scripts\dev.ps1 setup   # venv + pip + npm install
.\scripts\dev.ps1 smoke   # check your Gemini key: sends a short video, prints JSON
.\scripts\dev.ps1         # backend on :8000, frontend on :5173
.\scripts\dev.ps1 test    # backend tests
```

**macOS / Linux / Git Bash**

```bash
make setup && make smoke && make dev
```

**Deploying** (Cloud Run + Firebase Hosting + Cloud Scheduler): see [docs/deploy.md](docs/deploy.md).

Open http://localhost:5173. The page calls `GET /health` on the backend through the Vite proxy (`/api/*` → `:8000`). API docs: http://localhost:8000/docs.

### Measurement quick check

1. Print [`samples/mat/mat.pdf`](samples/mat/mat.pdf) at **100% scale** (4 A4 sheets) and tape them at the corners of a 100 × 90 cm rectangle (see [samples/photos/README.md](samples/photos/README.md)).
2. Start the stack as above, sign in as the quality inspector and open **Final measurement**: one photo of a garment on the mat gives every point in cm against the style's size chart (`POST /measurement/check`).
3. To measure accuracy against a tape, follow [samples/photos/README.md](samples/photos/README.md).

Never commit `.env`, service-account JSON or API keys. `.gitignore` already blocks them.

## Team

| | Owns |
|---|---|
| [@Aeshan-Rosa](https://github.com/Aeshan-Rosa) | Time study, line planning (Gemini video + OR-Tools), ADK role helpers, alerts (Gmail / Chat / Scheduler) |
| [@Lilvamp237](https://github.com/Lilvamp237) | Firebase data model, roles, workflow builder, ADK agent runtime, audit log, inline quality check, Model Armor |
| [@HasinduNimesh](https://github.com/HasinduNimesh) | Final measurement (ArUco mat + OpenCV), voice review, architecture diagram |
| [@Wicky2002](https://github.com/Wicky2002) | Frontend and dashboard, integration, demo video, submission |

Work is tracked as issues on the project board. Each issue names a backup owner; see [CONTRIBUTING.md](CONTRIBUTING.md).

## Built with Google AI

- **Gemini API** (`google-genai`): video time studies, defect detection, points of measure, workflow generation and plain-language explanations
- **Agent Development Kit (ADK)**: a coordinator agent plus role helpers (supervisor, quality inspector, merchandiser), each with a small fixed set of tools
- **Gemini Live API**: voice review of a time study ("ignore cycle 3") and hands-free inspection ("pass", "fail, stain on the pocket")
- **Google AI Studio**: prompt testing and API keys
- **Google OR-Tools**: line balancing
- **Firebase** (Auth + Firestore + Hosting), **Cloud Run**, **Cloud Storage** (big videos, signed upload URLs), **Cloud Scheduler**, **Gmail / Google Chat**
- **Model Armor**: screens what managers type into the workflow builder (template made by `scripts/deploy.sh setup`)
- **Google Antigravity**: used to build parts of the project (screenshots in `docs/antigravity/`)

## Using AI responsibly

LineSight plans work and checks clothes. It is not for watching or ranking workers. Videos are deleted once timing is done, every AI result is logged, a person approves every change, and we only claim accuracy we have measured.

## License

[MIT](LICENSE)
