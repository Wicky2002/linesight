# Deploying LineSight

```
browser ──> Firebase Hosting (frontend/dist) ──/api/**──> Cloud Run: linesight-api ──> Firestore
                 │                                              ├──> Gemini API (time study, quality, points, workflows, explanations)
                 └── Firebase Auth (sign-in)                    ├──> Model Armor (screens workflow requests)
                                                                ├──> Gmail SMTP / Google Chat (alerts)
Cloud Scheduler ──every minute──> POST /workflows/run-due ──────┘
```

Region: `asia-south1` (Mumbai, closest to Sri Lanka). To use another, change it in
`firebase.json` and pass `REGION=...` to the script.

## One-time setup

You need `gcloud`, Node 20+ and a Firebase project on the Blaze plan (Cloud Run needs billing).

1. **Project and APIs**
   ```bash
   export PROJECT_ID=your-project-id
   gcloud config set project $PROJECT_ID
   gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com \
     secretmanager.googleapis.com firestore.googleapis.com cloudscheduler.googleapis.com modelarmor.googleapis.com
   ```
2. **Firestore**: Firebase console > Firestore > Create database (production mode, `asia-south1`).
3. **Auth**: Firebase console > Authentication > enable Email/Password and Google.
   Add `your-project-id.web.app` to the authorised domains (it usually is already).
4. **Secrets** go in Secret Manager, never in the image or the repo. Each command waits for you
   to paste the value, then Enter and Ctrl+D (Ctrl+Z, Enter on Windows), so it stays out of shell history:
   ```bash
   gcloud secrets create gemini-api-key --data-file=-
   gcloud secrets create scheduler-token --data-file=-      # any long random string
   gcloud secrets create smtp-password --data-file=-        # optional: Gmail app password
   gcloud secrets create google-chat-webhook --data-file=-  # optional
   ```
5. **Service account permissions.** Cloud Run runs as the default compute service account
   (`PROJECT_NUMBER-compute@developer.gserviceaccount.com`):
   ```bash
   SA=$(gcloud projects describe $PROJECT_ID --format='value(projectNumber)')-compute@developer.gserviceaccount.com
   for role in roles/secretmanager.secretAccessor roles/datastore.user roles/modelarmor.user; do
     gcloud projects add-iam-policy-binding $PROJECT_ID --member=serviceAccount:$SA --role=$role
   done
   ```
6. **Model Armor and the video bucket.** `PROJECT_ID=$PROJECT_ID ./scripts/deploy.sh setup` creates the Model Armor
   template `linesight` (prompt injection, jailbreak and malicious-URL filters; `ARMOR_LOCATION`, default
   `us-central1`), gives the Cloud Run service account `roles/modelarmor.user`, and creates the upload bucket for big
   videos. `deploy.sh` (all) runs it first and passes `MODEL_ARMOR_TEMPLATE` and `UPLOAD_BUCKET` to the API.
   If the template can't be made, the API keeps its small local check, and the audit log says `safety:local`.
7. **Frontend config**: copy `frontend/.env.example` to `frontend/.env.production` and fill in the
   Firebase web config (Project settings > Your apps > Web). Leave `VITE_USE_MOCKS=never` in production.
8. **Seed data and people** (from your machine, with a service-account key kept outside the repo):
   ```bash
   python backend/scripts/seed.py
   python backend/scripts/set_role.py manager@yourteam.dev manager   # one per person
   ```

### Creating sign-in accounts

To create Auth users for every role (including supervisor, merchandiser, maintenance) on the hosted app:

```bash
python backend/scripts/create_accounts.py --dry-run --demo   # preview only
python backend/scripts/create_accounts.py --demo             # <role>@linesight.test for each role
python backend/scripts/create_accounts.py someone@yourteam.dev supervisor --line L1
```

New accounts get a random password printed once in the terminal — save it immediately; it is never written to a file or the repo. Existing accounts keep their password and only get the role claim / `users/{uid}` profile updated. `set_role.py` still works when you already have an account and only need the role.

## Deploy

```bash
PROJECT_ID=your-project-id ./scripts/deploy.sh          # API, then web, then the scheduler
PROJECT_ID=your-project-id ./scripts/deploy.sh api      # just the API
```

The script deploys:
- **API**: `gcloud run deploy --source backend` builds `backend/Dockerfile` with Cloud Build. Env vars:
  Firestore, Firebase auth, the ADK agent, `CORS_ORIGINS` for the Hosting domains. Secrets are mounted from
  Secret Manager. `GEMINI_MODEL`, `QUALITY_MODEL`, `MODEL_ARMOR_TEMPLATE`, `SMTP_USER` and `ALERT_EMAIL_TO`
  are passed through if set in your shell.
- **Web**: builds the frontend and deploys Hosting plus `firestore.rules`. Hosting sends `/api/**` to
  the Cloud Run service, so the browser only ever talks to one origin.
- **Scheduler**: a `linesight-run-due` job that calls `POST /workflows/run-due` every minute with the token.

## Check it

```bash
curl https://your-project-id.web.app/api/health      # {"status":"ok",...} through Hosting
python backend/scripts/check_live.py https://your-project-id.web.app   # page, API and sign-in protection; read-only
python backend/scripts/smoke_api.py                    # signed-in calls, see the script's help
```

## Limits to know

- Firebase Hosting gives a rewritten request **60 seconds**. Gemini calls (time study, quality) often take
  longer, so set `VITE_API_BASE` to the Cloud Run URL: see [Long Gemini calls](#long-gemini-calls-call-cloud-run-directly).
- **Uploads: 32 MB per request.** Hosting and Cloud Run both cap a request at 32 MB. Photos fit (10 MB / 15 MB).
  Time-study videos over 30 MB (up to 500 MB) go **straight from the browser to Cloud Storage** with a 15-minute
  signed URL (`POST /time-study/upload-url`), and the API reads them from there (`app/uploads.py`). `deploy.sh setup`
  creates the bucket `$PROJECT_ID-linesight-uploads` with CORS for the app, a rule that deletes anything older than
  a day, and the two roles the Cloud Run service account needs (Storage Object Admin on the bucket, Service Account
  Token Creator on itself, to sign without a key file). Without `UPLOAD_BUCKET`, videos over 30 MB are refused with
  a clear message.
- `AUTH_MODE=dev` must never be deployed. The script sets `firebase`.
- `SCHEDULER_INTERVAL_S` stays `0` on Cloud Run: several instances would each run the timer.

## What we learned on the first real deploy (10 Dec)

### Billing: only an Owner can link it
Cloud Run needs a billing account linked to the project. Only a project **Owner** or someone with the
**Project Billing Manager** role can link one; an Editor gets a permission error. If you are an Editor,
ask the Owner to link billing (Firebase console > Usage and billing, or Cloud console > Billing), then deploy.

### Windows: run deploy.sh in Git Bash
`scripts/deploy.sh` is a Bash script: run it in **Git Bash**, not PowerShell. The gcloud installer puts
gcloud in `%LOCALAPPDATA%\Google\Cloud SDK`, which Git Bash does not find on its own. Once per Git Bash
window (or in `~/.bashrc`):
```bash
SDK="$LOCALAPPDATA/Google/Cloud SDK/google-cloud-sdk"
export PATH="$SDK/bin:$PATH"
export CLOUDSDK_PYTHON="$SDK/platform/bundledpython/python.exe"   # gcloud's own Python
gcloud --version                                                  # should print versions, not "command not found"
```
Without `CLOUDSDK_PYTHON`, gcloud may pick up another Python on your machine and fail.

### Firebase CLI: sign in once
`deploy.sh web` uses the Firebase CLI through `npx`. It has its own sign-in, separate from
`gcloud auth login`. Run this once before the first web deploy:
```bash
npx --yes firebase-tools login
```

### What gets uploaded to Cloud Build
`gcloud run deploy --source backend` uploads the `backend` folder. `backend/.gcloudignore` keeps `.env`
(API keys), `.venv`, tests and scripts out of the upload. Check the list before deploying:
```bash
gcloud meta list-files-for-upload backend
```
If `.env` or anything under `.venv` is listed, fix `.gcloudignore` first.

### Long Gemini calls: call Cloud Run directly
Firebase Hosting stops a rewritten `/api` request after **60 seconds**, and Gemini calls (time study,
quality check) can take longer. So set `VITE_API_BASE` to the Cloud Run URL in `frontend/.env.production`
by default (find it with `gcloud run services describe linesight-api --region asia-south1 --format='value(status.url)'`):
```
VITE_API_BASE=https://linesight-api-xxxxxxxx.a.run.app
```
The browser then calls Cloud Run directly (up to its 300 s timeout). `CORS_ORIGINS` already allows the
Hosting domains. `.env.production` is not in git, so each person who deploys the web app sets it.

### Second route to Gemini (Roar AI, off by default)
When Google answers "busy" (429/503) or takes over 20 s, quality checks, garment measurement and workflow
drafts can ask the **same Gemini model** again through Roar AI before using the smaller fallback model.
The prompt and photos then pass through Roar AI, and each call uses its credits. The audit log shows
`gemini-3.8-flash (Roar AI)` for those answers. Time study, the agents and explanations don't use it.

To turn it on, store a Roar AI key (AI calls only, with a spending limit) and point the service at it:
```bash
gcloud secrets create roar-api-key --data-file=-     # paste the key, Enter, Ctrl+D (Ctrl+Z, Enter on Windows)
gcloud run services update linesight-api --region asia-south1 --update-secrets ROAR_API_KEY=roar-api-key:latest
```
To turn it off again:
```bash
gcloud run services update linesight-api --region asia-south1 --remove-secrets ROAR_API_KEY
```

### Local vs live sign-in
- `AUTH_MODE=dev` (backend) and `VITE_DEMO_LOGIN=true` (frontend) are for **local** `.env` files only.
  They let anyone pick a role without a password.
- The production build reads `frontend/.env.production`, not `frontend/.env`. Keep `VITE_DEMO_LOGIN`
  out of it, so the live site always uses real Firebase sign-in.
- `deploy.sh` sets `AUTH_MODE=firebase` on Cloud Run, whatever your local `.env` says.
