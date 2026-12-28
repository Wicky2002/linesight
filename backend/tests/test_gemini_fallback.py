"""Fallback to a second Gemini model when the primary is busy (issue #62) or too slow."""

from __future__ import annotations

import json
from types import SimpleNamespace

import httpx
import pytest

from app import gemini
from app.config import Settings


class _Busy(Exception):
    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code


class _Clock:
    """Stands in for `time`, so waits and slow models take no real time."""

    def __init__(self) -> None:
        self.now = 1000.0

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


class _FakeModels:
    def __init__(self, behaviour: dict[str, object], clock: _Clock | None = None) -> None:
        self.behaviour = behaviour
        self.clock = clock
        self.calls: list[str] = []
        self.limits_s: list[float] = []

    def generate_content(self, *, model: str, contents, config):  # noqa: ANN001
        self.calls.append(model)
        assert config.http_options.retry_options.attempts == 1  # the SDK must not retry on its own
        self.limits_s.append(config.http_options.timeout / 1000)
        outcome = self.behaviour[model]
        if self.clock and gemini.is_timeout_error(outcome if isinstance(outcome, Exception) else Exception()):
            self.clock.now += self.limits_s[-1]  # a timeout uses all the time it was given
        if isinstance(outcome, Exception):
            raise outcome
        return SimpleNamespace(text=outcome)


class _FakeClient:
    def __init__(self, behaviour: dict[str, object], clock: _Clock | None = None) -> None:
        self.models = _FakeModels(behaviour, clock)


@pytest.fixture(autouse=True)
def clock(monkeypatch: pytest.MonkeyPatch) -> _Clock:
    fake = _Clock()
    monkeypatch.setattr(gemini, "time", fake)
    return fake


@pytest.fixture(autouse=True)
def _clear_client_cache() -> None:
    gemini._client.cache_clear()
    gemini.last_model_used = None
    yield
    gemini._client.cache_clear()
    gemini.last_model_used = None


def _patch_settings(monkeypatch: pytest.MonkeyPatch, **overrides: object) -> None:
    data = {
        "gemini_api_key": "test-key",
        "gemini_model": "gemini-main",
        "gemini_fallback_model": "gemini-fallback",
        "gemini_force_ipv4": False,
        "roar_api_key": "",
    }
    data.update(overrides)
    monkeypatch.setattr(gemini, "settings", Settings(**data))


def _use_fake_client(monkeypatch: pytest.MonkeyPatch, fake: _FakeClient) -> None:
    monkeypatch.setattr(gemini, "new_client", lambda: fake)
    gemini._client.cache_clear()


def test_busy_main_uses_fallback(monkeypatch: pytest.MonkeyPatch, clock: _Clock) -> None:
    _patch_settings(monkeypatch)
    fake = _FakeClient(
        {
            "gemini-main": _Busy(503, "high demand"),
            "gemini-fallback": '{"ok": true}',
        }
    )
    _use_fake_client(monkeypatch, fake)

    data = gemini.generate_json(["prompt"], {"type": "object"})
    assert data == {"ok": True}
    # Retried after 1, 2, 4 and 8 s like before, then the fallback, all inside the main model's share.
    assert fake.models.calls == ["gemini-main"] * 5 + ["gemini-fallback"]
    assert clock.now - 1000 == 15
    assert gemini.last_model_used == "gemini-fallback"


def test_empty_fallback_keeps_original_error(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_settings(monkeypatch, gemini_fallback_model="")
    fake = _FakeClient({"gemini-main": _Busy(429, "quota exceeded")})
    _use_fake_client(monkeypatch, fake)

    with pytest.raises(gemini.GeminiError, match="quota exceeded"):
        gemini.generate_json(["prompt"], {"type": "object"})
    assert set(fake.models.calls) == {"gemini-main"}
    assert gemini.last_model_used is None


def test_other_errors_do_not_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_settings(monkeypatch)
    fake = _FakeClient({"gemini-main": _Busy(400, "invalid argument")})
    _use_fake_client(monkeypatch, fake)

    with pytest.raises(gemini.GeminiError, match="invalid argument"):
        gemini.generate_json(["prompt"], {"type": "object"})
    assert fake.models.calls == ["gemini-main"]
    assert gemini.last_model_used is None


def test_not_found_does_not_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_settings(monkeypatch)
    fake = _FakeClient({"gemini-main": _Busy(404, "model not found")})
    _use_fake_client(monkeypatch, fake)

    with pytest.raises(gemini.GeminiError, match="model not found"):
        gemini.generate_json(["prompt"], {"type": "object"})
    assert fake.models.calls == ["gemini-main"]


TIMEOUTS = [
    pytest.param(_Busy(504, "504 DEADLINE_EXCEEDED. Deadline expired"), id="gemini-504"),
    pytest.param(httpx.ReadTimeout("The read operation timed out"), id="client-timeout"),
]


@pytest.mark.parametrize("timeout", TIMEOUTS)
def test_slow_main_uses_fallback_once(monkeypatch: pytest.MonkeyPatch, clock: _Clock, timeout: Exception) -> None:
    _patch_settings(monkeypatch)
    fake = _FakeClient({"gemini-main": timeout, "gemini-fallback": '{"ok": true}'}, clock)
    _use_fake_client(monkeypatch, fake)

    assert gemini.generate_json(["prompt"], {"type": "object"}) == {"ok": True}
    assert fake.models.calls == ["gemini-main", "gemini-fallback"]
    assert fake.models.limits_s == [30, 25]
    assert gemini.last_model_used == "gemini-fallback"


@pytest.mark.parametrize("timeout", TIMEOUTS)
def test_both_models_too_slow_fails_within_a_minute(
    monkeypatch: pytest.MonkeyPatch, clock: _Clock, timeout: Exception
) -> None:
    _patch_settings(monkeypatch)
    fake = _FakeClient({"gemini-main": timeout, "gemini-fallback": timeout}, clock)
    _use_fake_client(monkeypatch, fake)

    with pytest.raises(gemini.GeminiError, match="Gemini call failed"):
        gemini.generate_json(["prompt"], {"type": "object"})
    assert fake.models.calls == ["gemini-main", "gemini-fallback"]
    assert clock.now - 1000 <= 60
    assert gemini.last_model_used is None


def test_busy_then_slow_main_still_leaves_time_for_the_fallback(monkeypatch: pytest.MonkeyPatch, clock: _Clock) -> None:
    _patch_settings(monkeypatch)
    fake = _FakeClient({"gemini-main": _Busy(503, "high demand"), "gemini-fallback": '{"ok": true}'}, clock)
    real = fake.models.generate_content

    def busy_then_slow(**kwargs):
        if len(fake.models.calls) == 2:
            fake.models.behaviour["gemini-main"] = httpx.ReadTimeout("timed out")
        return real(**kwargs)

    fake.models.generate_content = busy_then_slow
    _use_fake_client(monkeypatch, fake)

    assert gemini.generate_json(["prompt"], {"type": "object"}) == {"ok": True}
    assert fake.models.calls == ["gemini-main"] * 3 + ["gemini-fallback"]
    assert fake.models.limits_s == [30, 29, 27, 25]  # waiting to retry comes out of the main model's 30 s


def test_without_a_fallback_the_main_model_gets_all_the_time(monkeypatch: pytest.MonkeyPatch, clock: _Clock) -> None:
    _patch_settings(monkeypatch, gemini_fallback_model="")
    fake = _FakeClient({"gemini-main": httpx.ReadTimeout("timed out")}, clock)
    _use_fake_client(monkeypatch, fake)

    with pytest.raises(gemini.GeminiError, match="timed out"):
        gemini.generate_json(["prompt"], {"type": "object"})
    assert fake.models.limits_s == [55]


def test_the_real_sdk_does_not_repeat_a_timed_out_call(monkeypatch: pytest.MonkeyPatch) -> None:
    """The SDK retries client timeouts by itself (5 x 90 s here), so our limits must switch that off."""
    from google import genai
    from google.genai import types

    seen: list[tuple[str, float, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        model = request.url.path.split("/")[-1].split(":")[0]
        seen.append((model, request.extensions["timeout"]["read"], request.headers["X-Server-Timeout"]))
        if model == "gemini-main":
            raise httpx.ReadTimeout("The read operation timed out", request=request)
        answer = {"candidates": [{"content": {"role": "model", "parts": [{"text": json.dumps({"ok": True})}]}}]}
        return httpx.Response(200, json=answer)

    _patch_settings(monkeypatch)
    client = genai.Client(
        api_key="test-key",
        http_options=types.HttpOptions(
            timeout=90_000,
            retry_options=types.HttpRetryOptions(attempts=5, initial_delay=0.01, max_delay=0.01),
            client_args={"transport": httpx.MockTransport(handler)},
        ),
    )
    _use_fake_client(monkeypatch, client)

    assert gemini.generate_json(["prompt"], {"type": "object"}) == {"ok": True}
    # The clock is fake and does not move here, so the fallback is offered the whole 55 s.
    assert seen == [("gemini-main", 30, "30"), ("gemini-fallback", 55, "55")]


def test_time_study_and_agents_keep_their_long_limits(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.time_study import gemini as time_study

    _patch_settings(monkeypatch)
    monkeypatch.setattr(time_study, "settings", gemini.settings)
    assert time_study._default_client()._api_client._http_options.timeout == 300_000
    assert gemini.new_client()._api_client._http_options.timeout == 90_000
