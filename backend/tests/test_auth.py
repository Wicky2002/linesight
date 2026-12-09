"""Firebase Auth roles (#12): no token -> 401, wrong role -> 403, right role -> success."""

import dataclasses

import pytest

from app import auth
from tests.conftest import bearer


def test_me_requires_a_token(anon) -> None:
    assert anon.get("/auth/me").status_code == 401
    r = anon.get("/auth/me", headers={"Authorization": "Bearer expired-or-forged"})
    assert r.status_code == 401
    assert r.headers["www-authenticate"] == "Bearer"


def test_me_returns_the_role(anon) -> None:
    r = anon.get("/auth/me", headers=bearer("inspector"))
    assert r.status_code == 200
    assert r.json() | {"uid": "t-inspector", "role": "inspector", "has_role": True} == r.json()


@pytest.mark.parametrize(
    ("method", "path", "allowed", "denied"),
    [
        ("post", "/workflows/draft", "manager", "inspector"),
        ("get", "/workflows", "supervisor", "inspector"),
        ("post", "/workflows/wf_missing/run", "manager", "supervisor"),
        ("post", "/approvals/ap-seed-1/decide", "manager", "inspector"),
        ("get", "/audit", "manager", "engineer"),
        ("post", "/quality/check", "inspector", "manager"),
        ("get", "/approvals", "maintenance", None),
    ],
)
def test_roles_are_enforced(anon, method, path, allowed, denied) -> None:
    call = getattr(anon, method)
    assert call(path).status_code == 401  # no token
    if denied:
        r = call(path, headers=bearer(denied))
        assert r.status_code == 403, r.text
        assert denied in r.json()["detail"]["message"]
    # Right role gets past auth (it may still fail validation: 404 / 422 / 503, never 401 or 403).
    assert call(path, headers=bearer(allowed)).status_code not in (401, 403)
    assert call(path, headers=bearer("admin")).status_code not in (401, 403)


def test_account_without_role_is_told_to_ask_an_admin(anon) -> None:
    r = anon.get("/approvals", headers=bearer(None))
    assert r.status_code == 403
    assert "no role" in r.json()["detail"]["message"]


def test_dev_header_only_works_in_dev_mode(anon, monkeypatch) -> None:
    headers = {"X-Dev-User": "u-manager"}
    assert anon.get("/auth/me", headers=headers).status_code == 401
    monkeypatch.setattr(auth, "settings", dataclasses.replace(auth.settings, auth_mode="dev"))
    r = anon.get("/auth/me", headers=headers)
    assert r.status_code == 200 and r.json()["role"] == "manager"
    assert anon.get("/auth/me", headers={"X-Dev-User": "nobody"}).status_code == 401


def test_require_rejects_unknown_roles() -> None:
    with pytest.raises(ValueError):
        auth.require("superuser")


def test_api_prefix_from_firebase_hosting_is_accepted(anon) -> None:
    assert anon.get("/api/health").json()["status"] == "ok"
    assert anon.get("/health").json()["status"] == "ok"


def test_audit_log_names_people(client, store) -> None:
    from tests.conftest import bearer

    store.set("users", "u-named", {"name": "Nimal Perera", "role": "inspector"})
    store.add(
        "audit_log",
        {"actor": "user:u-named", "action": "quality.manual", "target": "x", "created_at": "2099-01-01T00:00:00"},
    )
    store.add(
        "audit_log",
        {"actor": "ai:quality", "action": "quality.check", "target": "y", "created_at": "2099-01-01T00:00:01"},
    )
    rows = client.get("/audit?limit=2", headers=bearer("manager")).json()
    assert [r.get("actor_name") for r in rows] == [None, "Nimal Perera"]
