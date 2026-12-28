"""The live check: passes on a healthy app and names what is wrong on a broken one (no network)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from check_live import Reply, run_checks  # noqa: E402

SITE = "https://demo.web.app"
API = "https://api.a.run.app"
PAGE = '<script type="module" crossorigin src="/assets/index-abc.js"></script><div id="root"></div>'
HEALTH = Reply(200, '{"status":"ok"}', {"access-control-allow-origin": SITE}, 0.2)


def healthy() -> dict[str, Reply]:
    return {
        f"{SITE}/": Reply(200, PAGE),
        f"{SITE}/assets/index-abc.js": Reply(200, "", {"content-type": "text/javascript"}),
        f"{SITE}/api/health": HEALTH,
        f"{SITE}/api/auth/me": Reply(401),
        f"{API}/health": HEALTH,
    }


def failed(replies: dict[str, Reply]) -> list[str]:
    return [label for ok, label, _ in run_checks(SITE + "/", API, lambda url, headers: replies[url]) if not ok]


def test_healthy_app_passes_every_check() -> None:
    assert failed(healthy()) == []


@pytest.mark.parametrize(
    ("url", "reply", "expected"),
    [
        (f"{SITE}/", Reply(0, "no connection"), ["web page loads", "app script loads"]),
        # Hosting sends the web page, with status 200, for a path that does not exist.
        (f"{SITE}/assets/index-abc.js", Reply(200, PAGE, {"content-type": "text/html"}), ["app script loads"]),
        (f"{SITE}/api/health", Reply(200, PAGE), ["API answers through Hosting"]),
        (f"{SITE}/api/health", Reply(200, '{"status":"ok"}', {}, 9.0), ["API is awake (under 3 s)"]),
        (f"{API}/health", Reply(200, '{"status":"ok"}'), ["browser may call it from the web app"]),
    ],
)
def test_names_what_is_wrong(url: str, reply: Reply, expected: list[str]) -> None:
    assert failed(healthy() | {url: reply}) == expected


def test_catches_the_dev_sign_in_left_on() -> None:
    def get(url: str, headers: dict[str, str]) -> Reply:
        return Reply(200, '{"uid":"u-manager"}') if "X-Dev-User" in headers else healthy()[url]

    assert [label for ok, label, _ in run_checks(SITE, None, get) if not ok] == ["API refuses the local dev sign-in"]
