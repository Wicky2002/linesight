"""Second route to the main Gemini model through Roar AI, used when Google is busy or slow."""

from __future__ import annotations

import base64
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from types import SimpleNamespace

import httpx
import pytest

from app import gemini, roar
from app.config import ROAR_BASE_URL, Settings
from app.quality import check

SCHEMA = {"type": "object", "properties": {"ok": {"type": "boolean"}}}
BUSY = "503 UNAVAILABLE. This model is currently experiencing high demand"


class _Google:
    """Fake google-genai client. `answers` maps a model to its reply text or to an error."""

    def __init__(self, answers: dict[str, object], clock: _Clock) -> None:
        self.models, self.answers, self.clock = self, answers, clock
        self.calls: list[tuple[str, float]] = []

    def generate_content(self, *, model: str, contents, config):  # noqa: ANN001
        limit_s = config.http_options.timeout / 1000
        self.calls.append((model, limit_s))
        answer = self.answers[model]
        if isinstance(answer, httpx.TimeoutException):
            self.clock.now += limit_s
        if isinstance(answer, Exception):
            raise answer
        return SimpleNamespace(text=answer)


class _Clock:
    now = 0.0

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


class _Roar:
    """A real local HTTP server in place of Roar AI."""

    def __init__(self) -> None:
        self.requests: list[tuple[str, str, dict]] = []
        self.status, self.reply = 200, '{"ok": true}'
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                outer.requests.append((self.path, self.headers["Authorization"], body))
                out = json.dumps({"choices": [{"message": {"content": outer.reply}}]}).encode()
                self.send_response(outer.status)
                self.send_header("Content-Length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)

            def log_message(self, *args) -> None: ...

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_port}/v1"


@pytest.fixture
def server():
    fake = _Roar()
    yield fake
    fake.server.shutdown()
    fake.server.server_close()


@pytest.fixture
def setup(monkeypatch: pytest.MonkeyPatch, server: _Roar):
    """Returns start(answers, **settings) -> the fake Google client."""
    monkeypatch.setattr(gemini, "last_model_used", None)

    def start(answers: dict[str, object], **overrides: object) -> _Google:
        values = {
            "gemini_api_key": "g-key",
            "gemini_model": "main",
            "gemini_fallback_model": "small",
            "quality_model": "",
            "roar_api_key": "r-key",
            "roar_base_url": server.url,
            **overrides,
        }
        clock = _Clock()
        google = _Google(answers, clock)
        monkeypatch.setattr(gemini, "time", clock)
        monkeypatch.setattr(gemini, "_client", lambda: google)
        for module in (gemini, roar, check):
            monkeypatch.setattr(module, "settings", Settings(**values))
        return google

    return start


def ask() -> dict:
    return gemini.generate_json(["prompt"], SCHEMA, system="be strict")


def test_off_by_default(monkeypatch: pytest.MonkeyPatch, setup, server: _Roar) -> None:
    monkeypatch.delenv("ROAR_API_KEY", raising=False)
    monkeypatch.delenv("ROAR_BASE_URL", raising=False)
    assert Settings().roar_api_key == ""
    assert Settings().roar_base_url == ROAR_BASE_URL

    google = setup({"main": RuntimeError(BUSY), "small": '{"ok": true}'}, roar_api_key="")
    assert ask() == {"ok": True}
    assert server.requests == []
    assert [m for m, _ in google.calls] == ["main"] * 5 + ["small"]  # retries as before
    assert google.calls[0][1] == 30


def test_not_used_when_google_answers(setup, server: _Roar) -> None:
    google = setup({"main": '{"ok": false}'})
    assert ask() == {"ok": False}
    assert google.calls == [("main", 20)]
    assert server.requests == []
    assert gemini.last_model_used == "main"


def test_busy_google_goes_straight_to_roar(setup, server: _Roar) -> None:
    google = setup({"main": RuntimeError(BUSY)})
    assert ask() == {"ok": True}
    assert [m for m, _ in google.calls] == ["main"]  # no 15 s of retries first
    assert gemini.last_model_used == "main (Roar AI)"

    [(path, auth, body)] = server.requests
    assert (path, auth) == ("/v1/chat/completions", "Bearer r-key")
    assert body["model"] == "main"
    assert body["temperature"] == 0
    assert body["messages"][0] == {"role": "system", "content": "be strict"}
    assert body["response_format"]["json_schema"]["schema"] == SCHEMA


def test_photos_are_sent_unchanged(setup, server: _Roar) -> None:
    setup({"main": RuntimeError(BUSY)})
    gemini.generate_json(["PIECE:", gemini.image_part(b"\xff\xd8photo", "image/jpeg", high_res=True)], SCHEMA)
    [(_, _, body)] = server.requests
    [message] = body["messages"]  # no system prompt, no system message
    text, photo = message["content"]
    assert text == {"type": "text", "text": "PIECE:"}
    kind, data = photo["image_url"]["url"].split(";base64,")
    assert kind == "data:image/jpeg"
    assert base64.b64decode(data) == b"\xff\xd8photo"


@pytest.mark.parametrize(
    ("status", "reply"),
    [(503, "{}"), (402, "{}"), (401, "{}"), (200, "not json"), (200, "[1]"), (200, None)],
)
def test_roar_problem_falls_back_to_the_small_model(setup, server: _Roar, status: int, reply: str | None) -> None:
    google = setup({"main": RuntimeError(BUSY), "small": '{"ok": true}'})
    server.status, server.reply = status, reply
    assert ask() == {"ok": True}
    assert [m for m, _ in google.calls] == ["main", "small"]
    assert len(server.requests) == 1  # asked once, not retried
    assert gemini.last_model_used == "small"


@pytest.mark.parametrize(
    "bad", [{"roar_base_url": "http://127.0.0.1:1/v1"}, {"roar_base_url": "x"}, {"roar_api_key": "ක"}]
)
def test_wrong_roar_settings_do_not_break_the_check(setup, bad: dict[str, str]) -> None:
    setup({"main": RuntimeError(BUSY), "small": '{"ok": true}'}, **bad)
    assert ask() == {"ok": True}
    assert gemini.last_model_used == "small"


def test_everything_slow_stays_within_a_minute(monkeypatch: pytest.MonkeyPatch, setup) -> None:
    slow = httpx.ReadTimeout("timed out")
    google = setup({"main": slow, "small": slow})
    limits: list[float] = []

    def slow_roar(*args) -> dict:
        limits.append(args[-1])
        google.clock.now += args[-1]
        raise roar.RoarError("no answer")

    monkeypatch.setattr(roar, "generate_json", slow_roar)
    with pytest.raises(gemini.GeminiError):
        ask()
    assert google.calls == [("main", 20), ("small", 10)]
    assert limits == [25]
    assert google.clock.now == 55
    assert gemini.last_model_used is None


def test_without_a_fallback_the_google_error_is_kept(setup, server: _Roar) -> None:
    setup({"main": RuntimeError(BUSY)}, gemini_fallback_model="")
    server.status = 500
    with pytest.raises(gemini.GeminiError, match="high demand"):
        ask()


def test_other_google_errors_do_not_use_roar(setup, server: _Roar) -> None:
    setup({"main": RuntimeError("400 invalid argument")})
    with pytest.raises(gemini.GeminiError, match="invalid argument"):
        ask()
    assert server.requests == []


def test_video_is_not_sent(setup) -> None:
    setup({})
    with pytest.raises(roar.RoarError, match="only text and photos"):
        roar.generate_json("main", [gemini.image_part(b"v", "video/mp4")], SCHEMA, None, 10)


def test_errors_and_logs_do_not_show_the_key(setup, server: _Roar, caplog: pytest.LogCaptureFixture) -> None:
    setup({"main": RuntimeError(BUSY), "small": '{"ok": true}'}, roar_api_key="r-secret-key")
    server.status = 401
    ask()
    assert "HTTP 401" in caplog.text
    assert "secret" not in caplog.text


def test_quality_check_records_the_route(setup, server: _Roar) -> None:
    import cv2
    import numpy as np

    setup({"main": RuntimeError(BUSY)})
    server.reply = json.dumps(
        {"photo_usable": True, "same_garment_view": True, "defects": [], "confidence": 0.9, "notes": ""}
    )
    noise = np.random.default_rng(0).integers(60, 200, (200, 200, 3), dtype=np.uint8)
    photo = cv2.imencode(".jpg", noise)[1].tobytes()
    result = check.check_piece(photo, "image/jpeg", photo, "image/jpeg", [{"id": "op-1", "name": "Hem"}])
    assert (result.result, result.model) == ("pass", "main (Roar AI)")
