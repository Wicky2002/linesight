"""Fill Firestore with LineSight demo data (one style, two lines, yesterday's production).

Run from the repo root:
    python backend/scripts/seed.py              # writes to the Firebase project in .env
    python backend/scripts/seed.py --dry-run    # prints what it would write, touches nothing

Needs FIREBASE_PROJECT_ID and GOOGLE_APPLICATION_CREDENTIALS (path to a service-account
JSON kept outside the repo) in .env. Seeding again overwrites the same documents; it never
deletes anything else. Re-run it each morning so "yesterday" has data.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from app.config import settings  # noqa: E402
from app.seed_data import build, load_into  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dry-run", action="store_true", help="print document counts and exit")
    args = parser.parse_args()

    if args.dry_run:
        for collection, docs in build().items():
            print(f"{collection:14} {len(docs):3} docs")
        return 0

    if not settings.firebase_project_id:
        print("FIREBASE_PROJECT_ID is not set in .env.", file=sys.stderr)
        return 2

    from app.db import FirestoreStore

    print(f"Seeding Firestore project '{settings.firebase_project_id}' ...")
    counts = load_into(FirestoreStore(settings.firebase_project_id))
    for collection, n in counts.items():
        print(f"{collection:14} {n:3} docs")
    print("Done.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
