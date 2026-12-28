#!/usr/bin/env bash
# Deploy LineSight: API to Cloud Run, frontend + Firestore rules to Firebase Hosting,
# and the Cloud Scheduler timer for workflows. See docs/deploy.md first (one-time setup).
#
#   PROJECT_ID=my-project ./scripts/deploy.sh            # everything
#   PROJECT_ID=my-project ./scripts/deploy.sh api        # only the API
#   PROJECT_ID=my-project ./scripts/deploy.sh web        # only Hosting + rules
#   PROJECT_ID=my-project ./scripts/deploy.sh scheduler  # only the timer
#   PROJECT_ID=my-project ./scripts/deploy.sh setup      # only the bucket for big videos + Model Armor template
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
: "${PROJECT_ID:?Set PROJECT_ID to your Firebase / Google Cloud project id}"
REGION="${REGION:-asia-south1}"          # must match firebase.json's rewrite region
SERVICE="${SERVICE:-linesight-api}"      # must match firebase.json's serviceId
WHAT="${1:-all}"

secret_flag() {  # --set-secrets for each secret that exists in Secret Manager
  local pairs=() name env
  for pair in "GEMINI_API_KEY=gemini-api-key" "SCHEDULER_TOKEN=scheduler-token" \
              "SMTP_PASSWORD=smtp-password" "GOOGLE_CHAT_WEBHOOK_URL=google-chat-webhook" \
              "ROAR_API_KEY=roar-api-key"; do
    env="${pair%%=*}"; name="${pair#*=}"
    if gcloud secrets describe "$name" --project "$PROJECT_ID" >/dev/null 2>&1; then
      pairs+=("$env=$name:latest")
    else
      echo "  (no secret '$name': $env stays empty)" >&2
    fi
  done
  [ ${#pairs[@]} -gt 0 ] && echo "--set-secrets=$(IFS=,; echo "${pairs[*]}")"
}

BUCKET="${UPLOAD_BUCKET:-$PROJECT_ID-linesight-uploads}"
ARMOR_LOCATION="${ARMOR_LOCATION:-us-central1}"
ARMOR_TEMPLATE="projects/$PROJECT_ID/locations/$ARMOR_LOCATION/templates/linesight"

runtime_sa() {  # the service account Cloud Run runs as (the default compute one unless set)
  local sa
  sa="$(gcloud run services describe "$SERVICE" --project "$PROJECT_ID" --region "$REGION"         --format='value(spec.template.spec.serviceAccountName)' 2>/dev/null || true)"
  if [ -z "$sa" ]; then
    sa="$(gcloud projects describe "$PROJECT_ID" --format='value(projectNumber)')-compute@developer.gserviceaccount.com"
  fi
  echo "$sa"
}

setup_storage() {
  echo "==> Storage: bucket gs://$BUCKET for time-study videos over 30 MB"
  gcloud storage buckets describe "gs://$BUCKET" --project "$PROJECT_ID" >/dev/null 2>&1 ||
    gcloud storage buckets create "gs://$BUCKET" --project "$PROJECT_ID" --location "$REGION" --uniform-bucket-level-access
  local tmp; tmp="$(mktemp -d)"
  cat > "$tmp/cors.json" <<JSON
[{"origin": ["https://$PROJECT_ID.web.app", "https://$PROJECT_ID.firebaseapp.com", "http://localhost:5173"],
  "method": ["PUT"], "responseHeader": ["Content-Type"], "maxAgeSeconds": 3600}]
JSON
  cat > "$tmp/lifecycle.json" <<JSON
{"rule": [{"action": {"type": "Delete"}, "condition": {"age": 1}}]}
JSON
  gcloud storage buckets update "gs://$BUCKET" --cors-file="$tmp/cors.json" --lifecycle-file="$tmp/lifecycle.json"
  rm -rf "$tmp"
  local sa; sa="$(runtime_sa)"
  gcloud storage buckets add-iam-policy-binding "gs://$BUCKET" --member "serviceAccount:$sa"     --role roles/storage.objectAdmin >/dev/null
  # Signing upload URLs without a key file goes through the IAM API as the service account itself.
  gcloud iam service-accounts add-iam-policy-binding "$sa" --project "$PROJECT_ID"     --member "serviceAccount:$sa" --role roles/iam.serviceAccountTokenCreator >/dev/null
}

setup_model_armor() {
  echo "==> Model Armor: template linesight (prompt injection + malicious URLs) in $ARMOR_LOCATION"
  gcloud services enable modelarmor.googleapis.com --project "$PROJECT_ID"
  gcloud model-armor templates describe linesight --project "$PROJECT_ID" --location "$ARMOR_LOCATION" >/dev/null 2>&1 ||
    gcloud model-armor templates create linesight --project "$PROJECT_ID" --location "$ARMOR_LOCATION"       --pi-and-jailbreak-filter-settings-enforcement=enabled       --pi-and-jailbreak-filter-settings-confidence-level=medium-and-above       --malicious-uri-filter-settings-enforcement=enabled ||
    { echo "  Model Armor template not created: the API keeps its local prompt-injection check." >&2; return 0; }
  gcloud projects add-iam-policy-binding "$PROJECT_ID" --member "serviceAccount:$(runtime_sa)"     --role roles/modelarmor.user >/dev/null
  MODEL_ARMOR_TEMPLATE="${MODEL_ARMOR_TEMPLATE:-$ARMOR_TEMPLATE}"
  export MODEL_ARMOR_TEMPLATE
}

deploy_api() {
  echo "==> API: Cloud Run service $SERVICE in $REGION"
  # Variables are joined with "@" (gcloud's ^@^ syntax) because CORS_ORIGINS itself has a comma.
  local env="FIREBASE_PROJECT_ID=$PROJECT_ID@DB_BACKEND=firestore@AUTH_MODE=firebase@AGENT_ENGINE=adk"
  env+="@SCHEDULER_INTERVAL_S=0@CORS_ORIGINS=https://$PROJECT_ID.web.app,https://$PROJECT_ID.firebaseapp.com"
  env+="@UPLOAD_BUCKET=$BUCKET"
  local v
  for v in GEMINI_MODEL QUALITY_MODEL MODEL_ARMOR_TEMPLATE SMTP_USER ALERT_EMAIL_TO; do
    [ -n "${!v:-}" ] && env+="@$v=${!v}"
  done
  # The API checks Firebase ID tokens itself, so Cloud Run lets requests through.
  # shellcheck disable=SC2046
  gcloud run deploy "$SERVICE" --project "$PROJECT_ID" --region "$REGION" \
    --source "$ROOT/backend" --allow-unauthenticated \
    --memory 1Gi --cpu 1 --timeout 300 --max-instances 3 \
    --set-env-vars "^@^$env" $(secret_flag)
}

deploy_web() {
  echo "==> Web: build the frontend, deploy Hosting and Firestore rules"
  [ -f "$ROOT/frontend/.env.production" ] || [ -f "$ROOT/frontend/.env" ] ||
    { echo "Missing frontend/.env.production (Firebase web config): see docs/deploy.md" >&2; exit 1; }
  (cd "$ROOT/frontend" && npm ci && npm run build)
  (cd "$ROOT" && npx --yes firebase-tools deploy --project "$PROJECT_ID" --only hosting,firestore:rules)
}

deploy_scheduler() {
  echo "==> Scheduler: POST /workflows/run-due every minute"
  local url token
  url="$(gcloud run services describe "$SERVICE" --project "$PROJECT_ID" --region "$REGION" --format='value(status.url)')"
  token="$(gcloud secrets versions access latest --secret scheduler-token --project "$PROJECT_ID")"
  local args=(--project "$PROJECT_ID" --location "$REGION" --schedule "* * * * *" --time-zone "Asia/Colombo"
    --uri "$url/workflows/run-due" --http-method POST --headers "X-Scheduler-Token=$token")
  gcloud scheduler jobs update http linesight-run-due "${args[@]}" 2>/dev/null ||
    gcloud scheduler jobs create http linesight-run-due "${args[@]}"
}

case "$WHAT" in
  api) deploy_api ;;
  web) deploy_web ;;
  scheduler) deploy_scheduler ;;
  setup) setup_storage; setup_model_armor ;;
  all) setup_storage; setup_model_armor; deploy_api; deploy_web; deploy_scheduler ;;
  *) echo "usage: $0 [all|api|web|scheduler|setup]" >&2; exit 2 ;;
esac
echo "Done. App: https://$PROJECT_ID.web.app"
