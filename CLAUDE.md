# LineSight: notes for Claude Code

## Commits and pull requests

- Never add a `Co-Authored-By:` line or a "Generated with Claude Code" line to commits or pull
  requests. The person running Claude Code is the author.
- Commit after each finished step (one change per commit, a short plain-English subject), not one
  big commit at the end.
- Work on a branch and open a pull request that closes the issue (`Closes #N`). Never push to `main`.
- Never commit `.env`, `.env.*` (except `.env.example`), service-account JSON or API keys.

## Layout

- `backend/`: FastAPI API (`app/`), pytest tests (`tests/`), scripts (`scripts/`). Python 3.12.
- `frontend/`: React + Vite + TypeScript.
- `docs/`: deploy guide, results, submission, demo script.

## Checks before opening a pull request

Backend (from `backend/`, with `.venv` active):

```
pytest -q
ruff check . --exclude .venv
ruff format --check . --exclude .venv
```

Frontend (from `frontend/`):

```
npx tsc -b
npm run lint
npm test
npm run build
```

Tests must not call Gemini, Firestore or any network service: use the in-memory store and fake
Gemini callers the existing tests use.
