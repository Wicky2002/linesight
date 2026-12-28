# LineSight

**An AI helper for garment factories: faster time studies, quality checks and easier work for managers.**
DevFest Sri Lanka 2026 · AI Kasthiram hackathon · Track 4: Future of Work

**Finalist:** one of the 12 finalists of AI Kasthiram. See us at the finale, DevFest Sri Lanka 2026 main conference, Monarch Imperial, Sunday 3 January 2027.

LineSight uses a phone camera and Google's Gemini to do three slow jobs on a garment line. It times each worker's task from a short video and works out the standard minute value (SMV). It checks pieces against a perfect sample to catch defects and trace them to the step that caused them. It measures finished garments on a printed marker mat against the buyer's size chart. Managers see everything on one dashboard and can set up their own automatic tasks just by typing what they want ("If defects go above 3%, alert the supervisor"). ADK agents run those tasks with a small, fixed set of tools, and a person approves every big change.

## Demo

- **Live app:** https://project-devfest-3b14c.web.app (judge logins under [Try it](#try-it-for-judges))
- **Demo video:** https://youtu.be/4DdSgruam2w (3 min). Every number in it comes from [docs/results.md](docs/results.md).

### Try it (for judges)

#### On the hosted app (no setup)

https://project-devfest-3b14c.web.app (Cloud Run + Firebase, kept running until 3 Jan 2027). Sign in with a judge account:

| Role | Email | Password |
|---|---|---|
| Industrial engineer | `judge-engineer@linesight.test` | `0-u7pj8nH2wy1HVz` |
| Quality inspector | `judge-inspector@linesight.test` | `rMFtBYH3o_pNaiR9` |
| Manager | `judge-manager@linesight.test` | `FXThINEBWDgYRpiN` |

Please don't change these passwords. Then follow the 5-minute path in the table below. If the hosted app is busy or you'd rather run it yourself, use the local run: same app, no accounts needed.

#### Run it locally (5 minutes)

Needs Python 3.12, Node 22+ and a free Gemini API key from [Google AI Studio](https://aistudio.google.com/apikey). No Firebase project needed: the backend uses built-in seed data and the login page shows a one-click role picker.

```bash
git clone https://github.com/Wicky2002/linesight.git && cd linesight && git lfs pull
cp .env.example .env                    # then set: GEMINI_API_KEY=...  AUTH_MODE=dev  DB_BACKEND=memory
cp frontend/.env.example frontend/.env  # then set: VITE_DEMO_LOGIN=true
make setup && make dev                  # Windows: .\scripts\dev.ps1 setup ; .\scripts\dev.ps1
```

Open http://localhost:5173 and pick a role on the login page.

#### What to try (about 5 minutes, hosted or local)

| Role to pick | What to try |
|---|---|
| Industrial engineer | **Time study**: upload [`samples/videos/synthetic-side-seam.mp4`](samples/videos) (or your own 1–2 minute phone video of a repeated task) → cycles, SMV, flagged cycles → **Line planning** → before/after plan |
| Quality inspector | **Inline quality**: [`samples/photos/quality/defect-broken-stitch.jpg`](samples/photos/quality) as the piece, `golden.jpg` as the golden sample → boxed defect and likely step. **Final measurement**: a photo of a garment on the printed [marker mat](samples/mat/mat.pdf) → cm ± per point, AQL decision |
| Manager | **Workflows**: type *"If Line 1 defects go above 2% over the last hour, alert the supervisor and open a maintenance ticket"* → Draft → Test on yesterday's data → Turn on. Then **Approvals**, **Audit log** and the **Dashboard** |

Full setup and deploy notes are under [How to run](#how-to-run).

## Architecture

Gemini and ADK sit at the core of every module:

![LineSight architecture](docs/architecture.png)

Full notes: [docs/architecture.md](docs/architecture.md).

## Screenshots

| | |
|---|---|
| Architecture (Gemini + ADK) | Printable ArUco measuring mat |
| ![Architecture](docs/architecture.svg) | ![ArUco mat](samples/mat/mat-preview.png) |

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

## Results so far

Measured on real garments and public datasets; details, method and caveats in [docs/results.md](docs/results.md).

| What | Result |
|---|---|
| Final measurement, 5 of our own shirts vs a tape measure | **0.54 cm** mean error (14 of 15 measurements within 1 cm), about 25 s per garment |
| Inline quality, our own stained T-shirt | Both stains found and boxed; piece failed against the clean golden sample |
| Inline quality, real sewing stitches ([StitchingNet](docs/results/quality-stitches.md)) | Small anomaly model: 1,374 of 2,021 defects caught (68%), 1 false alarm on 84 good photos; two denim defect types left out because their photos were lit differently. Gemini alone: 35 of 60 caught (lite model) |
| Anomaly model, real fabric ([AITEX, MVTec](docs/results/anomaly-real-fabric.md)) | On six fabrics it was not tuned on: 116 of 152 defects caught on the server (76%), 82 offline on a tablet (54%), with false alarms on about 3% of good photos. Most of the server's gain is on one fabric |
| Inline quality, real fabric (AITEX, MVTec carpet) | Gemini caught 26 of 30 defects, no false fails on 15 good photos |
| Time study, our own folding and sewing clips | 7 of 13 cycles timed within about 2 s, in about 30 s per clip; cycles it ran together were flagged for a person |

Small samples, measured once: read them as "about", not as benchmarks.

## Repo layout

```
backend/    Python 3.12 · FastAPI · google-genai · google-adk · OR-Tools · OpenCV
frontend/   React + Vite + TypeScript · Firebase Auth + Firestore
docs/       architecture, data model, deploy guide, results, API examples, Antigravity screenshots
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

1. Print [`samples/mat/mat.pdf`](samples/mat/mat.pdf) at **100% scale** (4 A4 sheets) and tape them at the corners of a 100 × 90 cm rectangle (see [samples/photos/README.md](samples/photos/README.md)). If the printer shrank the sheets (the 20 cm line measures 19 cm), set `MAT_MARKER_CM=11.4` in `.env` and lay the outer edges of the black squares 98 × 88 cm apart.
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

[MIT](LICENSE). The network weights in `backend/app/quality/weights` are Apache 2.0.
