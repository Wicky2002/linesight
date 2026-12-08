# Dev shortcuts (macOS/Linux/Git Bash). On Windows PowerShell use scripts/dev.ps1.
PY ?= python3
VENV = backend/.venv
BIN = $(VENV)/bin
ifeq ($(OS),Windows_NT)
  BIN = $(VENV)/Scripts
  PY = python
endif

.PHONY: setup backend frontend dev test lint smoke seed

setup:
	$(PY) -m venv $(VENV)
	$(BIN)/pip install -r backend/requirements-dev.txt
	cd frontend && npm install

backend:
	cd backend && ../$(BIN)/uvicorn app.main:app --reload --port 8000

frontend:
	cd frontend && npm run dev

dev:
	$(MAKE) -j2 backend frontend

test:
	cd backend && ../$(BIN)/pytest -q

lint:
	$(BIN)/ruff check backend --exclude backend/.venv
	$(BIN)/ruff format --check backend --exclude backend/.venv
	cd frontend && npm run lint && npx tsc -b

smoke:
	$(BIN)/python backend/scripts/smoke_gemini.py

seed:
	$(BIN)/python backend/scripts/seed.py
