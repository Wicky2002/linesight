"""Fallback to a second Gemini model when the primary is busy (issue #62)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app import gemini
from app.config import Settings


class _Busy(Exception):
    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code


class _FakeModels:
    def __init__(self, behaviour: dict[str, object]) -> None:
        self.behaviour = behaviour
        self.calls: list[str] = []

    def generate_content(self, *, model: str, contents, config):  # noqa: ANN001
        self.calls.append(model)
        outcome = self.behaviour[model]
        if isinstance(outcome, Exception):
            raise outcome
        return SimpleNamespace(text=outcome)


class _FakeClient:
    def __init__(self, behaviour: dict[str, object]) -> None:
        self.models = _FakeModels(behaviour)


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
    }
    data.update(overrides)
    monkeypatch.setattr(gemini, "settings", Settings(**data))


def _use_fake_client(monkeypatch: pytest.MonkeyPatch, fake: _FakeClient) -> None:
    monkeypatch.setattr(gemini, "new_client", lambda: fake)
    gemini._client.cache_clear()


def test_busy_main_uses_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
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
    assert fake.models.calls == ["gemini-main", "gemini-fallback"]
    assert gemini.last_model_used == "gemini-fallback"


def test_empty_fallback_keeps_original_error(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_settings(monkeypatch, gemini_fallback_model="")
    fake = _FakeClient({"gemini-main": _Busy(429, "quota exceeded")})
    _use_fake_client(monkeypatch, fake)

    with pytest.raises(gemini.GeminiError, match="quota exceeded"):
        gemini.generate_json(["prompt"], {"type": "object"})
    assert fake.models.calls == ["gemini-main"]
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
