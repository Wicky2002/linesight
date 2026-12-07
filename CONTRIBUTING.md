# Working on LineSight (hackathon rules)

We have until **Thu 10 Dec, 23:59 Sri Lanka time**. Small, demo-focused, merged often.

## Flow

1. Pick your issue on the board and move it to **In progress**.
2. Branch from `main`: `git switch -c 12-short-name` (issue number first).
3. Push early, open a draft PR with `Closes #12` in the description.
4. CI must be green (ruff + pytest for backend; oxlint + build for frontend). Merge yourself once it is; no review needed unless you ask for one.
5. Move the card to **Done** (closing the issue does it automatically).

## Staying flexible

- **Every issue names a backup.** If you're blocked, say so in the issue right away.
- **No update by the milestone's midpoint?** The backup may take the issue over. Comment first, then reassign. Nobody is offended; the demo matters more.
- Finished early? Take any unassigned or stalled issue in the same milestone.
- Keep interfaces stable: each module exposes JSON over FastAPI, so the frontend can use a hard-coded sample response until the real endpoint lands.

## Secrets

Only in `.env` (root) and `frontend/.env`. Never commit keys, service-account JSON, or customer data. If you leak a key, revoke it in AI Studio immediately.

## Samples

Big files in `samples/` go through Git LFS automatically (see `.gitattributes`). Keep clips under ~2 minutes and photos under ~2 MB. No faces in sample videos.

## Antigravity bonus

Build at least part of your work in Google Antigravity and save a screenshot to `docs/antigravity/<your-github-username>.png`.
