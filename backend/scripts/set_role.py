"""Give a Firebase Auth account its LineSight role (custom claim) and a users document.

Run from the repo root:
    python backend/scripts/set_role.py manager@yourteam.dev manager
    python backend/scripts/set_role.py inspector@yourteam.dev inspector --create --name "Demo Inspector"
    python backend/scripts/set_role.py sup1@yourteam.dev supervisor --line L1
    python backend/scripts/set_role.py --list

--create makes the account if it does not exist and asks you to type its password (never
put passwords in the repo; share demo passwords in the team's private chat).
The person must sign out and in again (or refresh their ID token) to get the new role.
"""

from __future__ import annotations

import argparse
import getpass
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from app.auth import ROLES  # noqa: E402
from app.config import settings  # noqa: E402
from app.db import FirestoreStore, firebase_app, now_iso  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("email", nargs="?")
    parser.add_argument("role", nargs="?", choices=ROLES)
    parser.add_argument("--create", action="store_true", help="create the account if missing (asks for a password)")
    parser.add_argument("--name", help="display name")
    parser.add_argument("--line", help="line id for supervisors, e.g. L1")
    parser.add_argument("--list", action="store_true", help="list accounts and their roles")
    args = parser.parse_args()

    if not settings.firebase_project_id:
        print("FIREBASE_PROJECT_ID is not set in .env.", file=sys.stderr)
        return 2
    from firebase_admin import auth

    app = firebase_app()

    if args.list:
        for u in auth.list_users(app=app).iterate_all():
            role = (u.custom_claims or {}).get("role", "-")
            print(f"{role:13} {u.email or '-':35} {u.uid}")
        return 0
    if not args.email or not args.role:
        parser.error("give an email and a role, or --list")

    try:
        user = auth.get_user_by_email(args.email, app=app)
    except auth.UserNotFoundError:
        if not args.create:
            print(f"No account for {args.email}. Add --create to make one.", file=sys.stderr)
            return 1
        password = getpass.getpass(f"Password for {args.email} (min 6 chars): ")
        if len(password) < 6:
            print("Password too short.", file=sys.stderr)
            return 1
        user = auth.create_user(email=args.email, password=password, display_name=args.name, app=app)
        print(f"Created {args.email}")

    claims = {**(user.custom_claims or {}), "role": args.role}
    auth.set_custom_user_claims(user.uid, claims, app=app)
    store = FirestoreStore(settings.firebase_project_id)
    store.set(
        "users",
        user.uid,
        {
            "name": args.name or user.display_name or args.email.split("@")[0],
            "email": args.email,
            "role": args.role,
            "line_id": args.line,
            "updated_at": now_iso(),
        },
        merge=True,
    )
    print(f"{args.email} is now '{args.role}' (uid {user.uid}). They must sign in again to pick it up.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
