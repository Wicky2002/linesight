#!/usr/bin/env bash
# Runs backend (:8000) and frontend (:5173) together. Ctrl+C stops both.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
BIN="$ROOT/backend/.venv/bin"; [ -d "$BIN" ] || BIN="$ROOT/backend/.venv/Scripts"
(cd "$ROOT/backend" && "$BIN/uvicorn" app.main:app --reload --port 8000) &
API=$!
trap 'kill $API 2>/dev/null' EXIT
cd "$ROOT/frontend" && npm run dev
