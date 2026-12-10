"""Create Firebase Auth sign-in accounts for LineSight roles.

Run from the repo root (needs FIREBASE_PROJECT_ID + service-account credentials):

    python backend/scripts/create_accounts.py --demo
    python backend/scripts/create_accounts.py supervisor@linesight.test supervisor
    python backend/scripts/create_accounts.py --demo --dry-run

--demo makes one account per role at <role>@linesight.test.
New accounts get a random password printed once to the terminal (never written to a file).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from app.accounts import create_accounts, demo_plans, parse_pair  # noqa: E402
from app.auth import ROLES  # noqa: E402
from app.config import settings  # noqa: E402
from app.db import FirestoreStore, firebase_app  # noqa: E402


class _FirebaseAuth:
    """Thin wrapper so app.accounts stays free of firebase_admin imports."""

    def __init__(self, app) -> None:
        from firebase_admin import auth

        self._auth = auth
        self._app = app

    def get_user_by_email(self, email: str):
        return self._auth.get_user_by_email(email, app=self._app)

    def create_user(self, *, email: str, password: str, display_name: str | None = None):
        return self._auth.create_user(email=email, password=password, display_name=display_name, app=self._app)

    def set_custom_user_claims(self, uid: str, claims: dict) -> None:
        self._auth.set_custom_user_claims(uid, claims, app=self._app)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("email", nargs="?", help="email for a single account")
    parser.add_argument("role", nargs="?", choices=ROLES, help="role for that account")
    parser.add_argument("--demo", action="store_true", help="create one account per role at <role>@linesight.test")
    parser.add_argument("--name", help="display name (single-account mode)")
    parser.add_argument("--line", help="line id for supervisors, e.g. L1")
    parser.add_argument("--dry-run", action="store_true", help="print what would happen; change nothing")
    args = parser.parse_args()

    if args.demo:
        plans = demo_plans()
    elif args.email and args.role:
        plans = [parse_pair(args.email, args.role, name=args.name, line_id=args.line)]
    else:
        parser.error("give email + role, or --demo")

    if not settings.firebase_project_id and not args.dry_run:
        print("FIREBASE_PROJECT_ID is not set in .env.", file=sys.stderr)
        return 2

    if args.dry_run and not settings.firebase_project_id:
        # No Firebase needed: still show the plan.
        class _DryAuth:
            def get_user_by_email(self, email: str):
                raise LookupError("not found")

            def create_user(self, **kwargs):  # pragma: no cover
                raise RuntimeError("dry-run")

            def set_custom_user_claims(self, uid, claims):  # pragma: no cover
                raise RuntimeError("dry-run")

        class _DryStore:
            def set(self, *a, **k):  # pragma: no cover
                raise RuntimeError("dry-run")

        results = create_accounts(plans, auth=_DryAuth(), store=_DryStore(), dry_run=True)
    else:
        app = firebase_app()
        results = create_accounts(
            plans,
            auth=_FirebaseAuth(app),
            store=FirestoreStore(settings.firebase_project_id),
            dry_run=args.dry_run,
        )

    for result in results:
        print(result.message)
        if result.password:
            # Print once to the terminal only — never log or write to a file.
            print(f"  password (save now): {result.password}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
