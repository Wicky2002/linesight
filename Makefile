# Dev shortcuts (macOS/Linux/Git Bash). On Windows PowerShell prefer scripts/dev.ps1.
# Prefer python3.12 when installed so the venv matches CI / Dockerfile.
VENV = backend/.venv

ifeq ($(OS),Windows_NT)
  BIN = $(VENV)/Scripts
  PY ?= python
else
  BIN = $(VENV)/bin
  ifneq ($(shell command -v python3.12 2>/dev/null),)
    PY ?= python3.12
  else
    PY ?= python3
  endif
endif

.PHONY: setup backend frontend dev test lint smoke seed warn-python

warn-python:
	@ver=`$(BIN)/python -c "import sys; print('%d.%d.%d' % sys.version_info[:3])" 2>/dev/null || true`; \
	if [ -n "$$ver" ] && ! echo "$$ver" | grep -q '^3\.12\.'; then \
	  echo "WARNING: backend/.venv is Python $$ver, but LineSight needs 3.12."; \
	  echo "Install 3.12, delete backend/.venv, then re-run: make setup"; \
	fi

setup:
	@echo "Using Python: $(PY)"
	$(PY) -m venv $(VENV)
	@$(MAKE) warn-python
	$(BIN)/pip install -r backend/requirements-dev.txt
	cd frontend && npm install

backend: warn-python
	cd backend && ../$(BIN)/uvicorn app.main:app --reload --port 8000

frontend:
	cd frontend && npm run dev

dev:
	$(MAKE) -j2 backend frontend

test: warn-python
	cd backend && ../$(BIN)/pytest -q

lint: warn-python
	$(BIN)/ruff check backend --exclude backend/.venv
	$(BIN)/ruff format --check backend --exclude backend/.venv
	cd frontend && npm run lint && npx tsc -b

smoke: warn-python
	$(BIN)/python backend/scripts/smoke_gemini.py

seed: warn-python
	$(BIN)/python backend/scripts/seed.py
