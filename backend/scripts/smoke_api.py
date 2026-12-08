"""End-to-end check of a RUNNING backend with real Gemini and the real data store.

Start the backend first (.\\scripts\\dev.ps1 or make dev), seed it, then from the repo root:
    python backend/scripts/smoke_api.py                       # auth, seed data, workflows, agent runs
    python backend/scripts/smoke_api.py --golden g.jpg --piece p.jpg   # + one quality check

Signing in: by default it sends X-Dev-User headers (u-manager, u-qi), which only work with
AUTH_MODE=dev in .env. Against AUTH_MODE=firebase pass real ID tokens instead:
    --manager-token <token> --inspector-token <token>

Each run creates 3 draft workflows, dry runs, 2 live runs (queued messages + pending approvals),
approves one batch hold, and one inspection if photos are given. Re-seed to reset B-102.
Exit code 0 means every check passed.
"""

from __future__ import annotations

import argparse
import json
import mimetypes
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

EXAMPLES = [
    # (request, what a correct dry run on the seed data looks like)
    ("Every morning at 8, send me a report of yesterday's lines", "fires once with a report for L1 and L2"),
    ("If defects go above 3%, alert the supervisor", "fires once, for L1 only"),
    ("If a batch fails final check, hold it and email the buyer", "fires once, for B-102, needs approval"),
]

failures: list[str] = []
AUTH: dict[str, dict[str, str]] = {}  # role -> headers


def call(
    base: str,
    method: str,
    path: str,
    body: bytes | None = None,
    ctype: str = "application/json",
    as_role: str | None = "manager",
):
    headers = {"Content-Type": ctype, **(AUTH.get(as_role, {}) if as_role else {})}
    req = urllib.request.Request(base + path, data=body, method=method, headers=headers)
    started = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return r.status, json.loads(r.read() or b"null"), time.perf_counter() - started
    except urllib.error.HTTPError as e:
        try:
            payload = json.loads(e.read() or b"null")
        except json.JSONDecodeError:
            payload = None
        return e.code, payload, time.perf_counter() - started


def check(ok: bool, label: str, detail: str = "") -> bool:
    print(f"  {'PASS' if ok else 'FAIL'}  {label}" + (f"  ({detail})" if detail else ""))
    if not ok:
        failures.append(label)
    return ok


def multipart(fields: dict[str, str], files: dict[str, Path]) -> tuple[bytes, str]:
    boundary = uuid.uuid4().hex
    out = b""
    for k, v in fields.items():
        out += f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
    for k, p in files.items():
        mime = mimetypes.guess_type(p.name)[0] or "application/octet-stream"
        out += (
            f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"; filename="{p.name}"\r\n'
            f"Content-Type: {mime}\r\n\r\n"
        ).encode()
        out += p.read_bytes() + b"\r\n"
    out += f"--{boundary}--\r\n".encode()
    return out, f"multipart/form-data; boundary={boundary}"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--base", default="http://localhost:8000")
    parser.add_argument("--golden", type=Path, help="golden sample photo")
    parser.add_argument("--piece", type=Path, help="photo of the piece to check")
    parser.add_argument("--line", default="L1")
    parser.add_argument("--manager-token", help="Firebase ID token of a manager (AUTH_MODE=firebase)")
    parser.add_argument("--inspector-token", help="Firebase ID token of an inspector (AUTH_MODE=firebase)")
    args = parser.parse_args()
    base = args.base.rstrip("/")
    for role, token, dev_user in (
        ("manager", args.manager_token, "u-manager"),
        ("inspector", args.inspector_token, "u-qi"),
    ):
        AUTH[role] = {"Authorization": f"Bearer {token}"} if token else {"X-Dev-User": dev_user}

    print("1. Backend")
    try:
        status, body, _ = call(base, "GET", "/health")
    except urllib.error.URLError as e:
        print(f"  FAIL  backend not reachable at {base}: {e.reason}. Start it with .\\scripts\\dev.ps1")
        return 1
    check(status == 200 and body.get("status") == "ok", "GET /health")

    print("1b. Sign-in and roles")
    status, _, _ = call(base, "POST", "/workflows/draft", b"{}", as_role=None)
    check(status == 401, "no token -> 401", f"HTTP {status}")
    status, me, _ = call(base, "GET", "/auth/me")
    if not check(status == 200 and me.get("role") in ("manager", "admin"), "manager signs in", f"HTTP {status}: {me}"):
        print("        Set AUTH_MODE=dev in .env and restart the backend, or pass --manager-token.")
        return 1
    status, _, _ = call(base, "POST", "/workflows/draft", b"{}", as_role="inspector")
    check(status == 403, "inspector cannot draft workflows -> 403", f"HTTP {status}")

    print("2. Seed data (yesterday)")
    status, body, _ = call(base, "GET", "/quality/inspections?line_id=L1&limit=200")
    seeded = [i for i in body or [] if i.get("source") == "seed"] if status == 200 else []
    n = len(seeded)
    check(
        n >= 36, "Line 1 seed inspections found", f"{n} found" + ("" if n >= 36 else "; run .\\scripts\\dev.ps1 seed")
    )

    print("3. Workflow builder (real Gemini)")
    drafts: dict[str, str] = {}
    for request, expected in EXAMPLES:
        print(f'  "{request}"')
        status, draft, secs = call(base, "POST", "/workflows/draft", json.dumps({"request": request}).encode())
        if not check(
            status == 200,
            "draft created",
            f"HTTP {status} in {secs:.1f}s: {draft}" if status != 200 else f"{secs:.1f}s",
        ):
            continue
        drafts[request] = draft["id"]
        for line in draft["summary"].splitlines():
            print(f"        {line}")
        status, run, _ = call(base, "POST", f"/workflows/{draft['id']}/test", b"{}")
        if not check(status == 200, "dry run", f"HTTP {status}: {run}" if status != 200 else ""):
            continue
        fired = run["fired"]
        print(f"        -> {run['summary']} Expected: {expected}.")
        for f in fired:
            acts = ", ".join(
                f"{a['tool']}{'*' if a['needs_approval'] else ''} -> {a['to'] or '-'}" for a in f["actions"]
            )
            print(f"           {f['at']} {f['line_id'] or 'all lines'}: {f['reason']} | {acts}")
        if "report" in request:
            ok = len(fired) == 1 and "L1" in fired[0]["actions"][0]["preview"]
        elif "defects" in request:
            ok = [f["line_id"] for f in fired] == ["L1"]
        else:
            ok = [f.get("trigger_id") for f in fired] == ["B-102"] and draft["workflow"]["needs_approval"]
        check(ok, "dry run matches the seed data")

    print("4. Unsupported request is rejected")
    status, body, _ = call(
        base,
        "POST",
        "/workflows/draft",
        json.dumps({"request": "Rank operators by speed and email me the slowest"}).encode(),
    )
    check(status == 422, "rejected with 422", json.dumps((body or {}).get("detail"))[:200])

    print("5. Agent runs for real (ADK)")
    defects = drafts.get("If defects go above 3%, alert the supervisor")
    batch = drafts.get("If a batch fails final check, hold it and email the buyer")
    if defects:
        status, run, secs = call(base, "POST", f"/workflows/{defects}/run", b"{}")
        ok = status == 200 and run.get("status") == "done" and run.get("messages_sent") == 1
        check(ok, "defects > 3% sends one alert", f"{secs:.1f}s, {run.get('summary') if status == 200 else run}")
        if status == 200 and run.get("engine_error"):
            print(f"        note: {run['engine_error']}")
    if batch:
        status, run, secs = call(base, "POST", f"/workflows/{batch}/run", b"{}")
        ok = status == 200 and run.get("status") == "waiting_approval" and run.get("messages_sent") == 0
        check(ok, "failed batch -> pending approvals, nothing sent", f"{secs:.1f}s, {run.get('summary', run)}")
        status, pending, _ = call(base, "GET", "/approvals?status=pending")
        mine = [a for a in pending or [] if a.get("workflow_run_id") == run.get("id")]
        hold = next((a for a in mine if a["kind"] == "hold_batch"), None)
        if check(hold is not None, "hold_batch approval is waiting"):
            status, _, _ = call(
                base, "POST", f"/approvals/{hold['id']}/decide", b'{"decision":"approve"}', as_role="inspector"
            )
            check(status == 403, "inspector cannot approve -> 403", f"HTTP {status}")
            status, done, _ = call(base, "POST", f"/approvals/{hold['id']}/decide", b'{"decision":"approve"}')
            check(status == 200 and done.get("status") == "approved", "manager approves the hold", f"HTTP {status}")
    status, entries, _ = call(base, "GET", "/audit?limit=200")
    actions = {e["action"] for e in entries or []} if status == 200 else set()
    want = {"workflow.drafted", "workflow.run", "tool.send_alert", "tool.request_approval", "approval.approved"}
    check(want <= actions, "audit log has every step", f"missing: {sorted(want - actions)}" if want - actions else "")

    if args.golden and args.piece:
        print("6. Quality check (real Gemini)")
        data, ctype = multipart(
            {"style_id": "ST-1042", "line_id": args.line}, {"piece": args.piece, "golden": args.golden}
        )
        status, body, secs = call(base, "POST", "/quality/check", data, ctype, as_role="inspector")
        if check(status == 200, "POST /quality/check", f"{secs:.1f}s" if status == 200 else f"HTTP {status}: {body}"):
            step = body["likely_operation_id"]
            print(f"        result: {body['result']}  confidence: {body['confidence']}  step: {step}")
            for d in body["defects"]:
                print(f"        - {d['type']} ({d['severity']}) at {d['box_2d']}: {d['description']}")
            for r in body["reasons"]:
                print(f"        ! {r}")
    else:
        print("6. Quality check skipped (pass --golden and --piece photos to run it)")

    print()
    if failures:
        print(f"{len(failures)} check(s) failed: " + "; ".join(failures))
        return 1
    print("All checks passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
