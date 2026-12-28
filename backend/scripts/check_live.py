"""Quick check that the deployed app is ready, for example before a demo.

Run from the repo root (no sign-in, no Gemini calls, nothing is written):
    python backend/scripts/check_live.py https://your-project-id.web.app
    python backend/scripts/check_live.py https://your-project-id.web.app --api https://linesight-api-xxxx.a.run.app

It checks that the web page and its script load, that the API answers through Hosting, and that the API
refuses requests without a sign-in (also the X-Dev-User header, which only works with AUTH_MODE=dev).
With --api it also checks the Cloud Run address the browser calls directly (VITE_API_BASE).
The first API answer can be slow while Cloud Run starts, so running this also wakes the server up.

It does not sign in or test Gemini: use smoke_api.py for that. Exit code 0 means every check passed.
"""

from __future__ import annotations

import argparse
import json
import re
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field

TIMEOUT_S = 60
SLOW_S = 3.0


@dataclass
class Reply:
    status: int  # 0 when there was no answer at all
    body: str = ""
    headers: dict[str, str] = field(default_factory=dict)  # lower-case names
    seconds: float = 0.0


Fetch = Callable[[str, dict[str, str]], Reply]
Result = tuple[bool, str, str]  # passed, what was checked, detail


def fetch(url: str, headers: dict[str, str]) -> Reply:
    started = time.perf_counter()
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=TIMEOUT_S) as r:
            status, raw, got = r.status, r.read(), r.headers
    except urllib.error.HTTPError as e:
        status, raw, got = e.code, e.read(), e.headers
    except OSError as e:  # no connection, DNS failure, timeout
        return Reply(0, str(e), {}, time.perf_counter() - started)
    return Reply(
        status, raw.decode("utf-8", "replace"), {k.lower(): v for k, v in got.items()}, time.perf_counter() - started
    )


def check_health(url: str, get: Fetch, label: str, headers: dict[str, str] | None = None) -> tuple[Result, Reply]:
    reply = get(url, headers or {})
    try:
        body = json.loads(reply.body)
    except json.JSONDecodeError:
        body = None  # Hosting answers an unknown path with the web page and status 200
    ok = reply.status == 200 and isinstance(body, dict) and body.get("status") == "ok"
    detail = f"{reply.seconds:.1f} s" if ok else f"HTTP {reply.status}: {reply.body[:80]!r}"
    return (ok, label, detail), reply


def run_checks(site: str, api: str | None = None, get: Fetch = fetch) -> list[Result]:
    site = site.rstrip("/")
    results: list[Result] = []

    page = get(site + "/", {})
    results.append((page.status == 200 and 'id="root"' in page.body, "web page loads", f"HTTP {page.status}"))

    script = re.search(r'<script[^>]+src="(/assets/[^"]+\.js)"', page.body)
    if script:
        js = get(site + script.group(1), {})
        ok = js.status == 200 and "javascript" in js.headers.get("content-type", "")
        results.append((ok, "app script loads", f"HTTP {js.status}, {js.headers.get('content-type', 'no type')}"))
    else:
        results.append((False, "app script loads", "no script found in the page"))

    first, _ = check_health(site + "/api/health", get, "API answers through Hosting")
    results.append(first)
    if first[0]:
        (ok, label, detail), again = check_health(site + "/api/health", get, f"API is awake (under {SLOW_S:g} s)")
        results.append((ok and again.seconds < SLOW_S, label, detail))

    for label, headers in (
        ("API refuses a request without a sign-in", {}),
        ("API refuses the local dev sign-in", {"X-Dev-User": "u-manager"}),
    ):
        reply = get(site + "/api/auth/me", headers)
        results.append((reply.status == 401, label, f"HTTP {reply.status}"))

    if api:
        direct, reply = check_health(
            api.rstrip("/") + "/health", get, "API answers on its own address", {"Origin": site}
        )
        results.append(direct)
        allowed = reply.headers.get("access-control-allow-origin")
        results.append((allowed == site, "browser may call it from the web app", f"allowed origin: {allowed}"))
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("site", help="address of the web app, e.g. https://your-project-id.web.app")
    parser.add_argument("--api", help="Cloud Run address of the API (VITE_API_BASE in frontend/.env.production)")
    args = parser.parse_args()

    results = run_checks(args.site, args.api)
    for ok, label, detail in results:
        print(f"  {'PASS' if ok else 'FAIL'}  {label}  ({detail})")
    failed = sum(not ok for ok, _, _ in results)
    print(f"\n{failed} of {len(results)} checks failed." if failed else f"\nAll {len(results)} checks passed.")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
