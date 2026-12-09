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
6. **Model Armor (optional, recommended).** Security > Model Armor > Create template in
   `asia-south1` with *Prompt injection and jailbreak detection* on. Export its name before deploying:
   `export MODEL_ARMOR_TEMPLATE=projects/$PROJECT_ID/locations/asia-south1/templates/linesight`.
   Without it the API uses a small local check, and the audit log says `safety:local`.
7. **Frontend config**: copy `frontend/.env.example` to `frontend/.env.production` and fill in the
   Firebase web config (Project settings > Your apps > Web). Leave `VITE_USE_MOCKS=never` in production.
8. **Seed data and people** (from your machine, with a service-account key kept outside the repo):
   ```bash
   python backend/scripts/seed.py
   python backend/scripts/set_role.py manager@yourteam.dev manager   # one per person
   ```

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
python backend/scripts/smoke_api.py                    # signed-in calls, see the script's help
```

## Limits to know

- Firebase Hosting gives a rewritten request **60 seconds**. A long time-study video can take longer.
  If it does, set `VITE_API_BASE=https://linesight-api-....run.app` in `frontend/.env.production` so the app
  calls Cloud Run directly (up to the 300 s set above). `CORS_ORIGINS` already allows the Hosting domains.
- **Uploads: 32 MB per request.** Hosting and Cloud Run both cap a request at 32 MB. The quality photo (10 MB)
  and measurement photo (15 MB) fit. The time-study API accepts videos up to 500 MB locally, but **deployed, a video
  must be under ~31 MB**: record the operation at 720p for 1–2 minutes (about 10–25 MB on most phones), or trim it.
  Lifting this needs the browser to upload straight to Cloud Storage and the API to read it from there. That is not built yet.
- `AUTH_MODE=dev` must never be deployed. The script sets `firebase`.
- `SCHEDULER_INTERVAL_S` stays `0` on Cloud Run: several instances would each run the timer.
