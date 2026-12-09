"""Sign in like the web app does and check what the backend sees (for testing before the login screen exists).

Run from the repo root, with the backend running:
    python backend/scripts/login.py manager@linesight.test            # sign in, call GET /auth/me
    python backend/scripts/login.py manager@linesight.test --token    # also print the ID token

The password is asked for and never stored. The ID token lasts one hour; paste it into
http://localhost:8000/docs -> Authorize, or pass it to smoke_api.py --manager-token.
Uses the Firebase web API key from frontend/.env (VITE_FIREBASE_API_KEY).
"""

from __future__ import annotations

import argparse
import getpass
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

import app.config  # noqa: E402,F401  (loads .env and the IPv4 fix)


def web_api_key() -> str | None:
    key = os.getenv("VITE_FIREBASE_API_KEY") or os.getenv("FIREBASE_WEB_API_KEY")
    env = ROOT / "frontend" / ".env"
    if not key and env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            if line.startswith("VITE_FIREBASE_API_KEY="):
                key = line.split("=", 1)[1].strip()
    return key or None


def post_json(url: str, body: dict) -> tuple[int, dict]:
    req = urllib.request.Request(
        url, data=json.dumps(body).encode(), method="POST", headers={"Content-Type": "application/json"}
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("email")
    parser.add_argument("--base", default="http://localhost:8000")
    parser.add_argument("--token", action="store_true", help="print the ID token too")
    args = parser.parse_args()

    key = web_api_key()
    if not key:
        print("No Firebase web API key: set VITE_FIREBASE_API_KEY in frontend/.env.", file=sys.stderr)
        return 2
    password = getpass.getpass(f"Password for {args.email}: ")
    status, body = post_json(
        f"https://identitytoolkit.googleapis.com/v1/accounts:signInWithPassword?key={key}",
        {"email": args.email, "password": password, "returnSecureToken": True},
    )
    if status != 200:
        print(f"Sign-in failed: {body.get('error', {}).get('message', body)}", file=sys.stderr)
        return 1
    token = body["idToken"]
    print(f"Signed in to Firebase as {args.email}.")

    req = urllib.request.Request(args.base.rstrip("/") + "/auth/me", headers={"Authorization": f"Bearer {token}"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            me = json.loads(r.read())
        print(f"Backend sees: uid={me['uid']} role={me['role']} name={me.get('name')}")
        if not me.get("role"):
            print("No role in the token: run set_role.py for this account, then sign in again.")
    except urllib.error.HTTPError as e:
        print(f"Backend said HTTP {e.code}: {e.read().decode()[:300]}", file=sys.stderr)
        return 1
    except urllib.error.URLError as e:
        print(f"Backend not reachable at {args.base}: {e.reason}. Start it with .\\scripts\\dev.ps1", file=sys.stderr)
        return 1

    if args.token:
        print("\nID token (valid ~1 hour):\n" + token)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
