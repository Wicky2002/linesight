"""POST /time-study/live-token: the browser gets a one-use Gemini Live token, never the key (#24)."""

from __future__ import annotations

from app import gemini
from tests.conftest import bearer


def test_engineer_gets_a_token_for_the_live_model(client, monkeypatch) -> None:
    seen = {}

    def fake(model: str, minutes: int = 15) -> str:
        seen["model"] = model
        return "auth_tokens/abc"

    monkeypatch.setattr(gemini, "live_token", fake)
    r = client.post("/time-study/live-token", headers=bearer("engineer"))
    assert r.status_code == 200
    assert r.json()["token"] == "auth_tokens/abc"
    assert r.json()["model"] == seen["model"]


def test_without_a_key_it_says_so(client) -> None:
    r = client.post("/time-study/live-token", headers=bearer("engineer"))
    assert r.status_code == 503
    assert "GEMINI_API_KEY" in r.json()["detail"]["message"]


def test_only_engineers(client, anon) -> None:
    assert client.post("/time-study/live-token", headers=bearer("inspector")).status_code == 403
    assert anon.post("/time-study/live-token").status_code == 401
