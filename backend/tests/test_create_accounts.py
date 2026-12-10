"""Tests for Firebase account creation (issue #64) — fake auth/store, no network."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pytest

from app.accounts import (
    UserNotFoundError,
    create_accounts,
    demo_plans,
    ensure_account,
    parse_pair,
)
from app.auth import ROLES
from app.db import MemoryStore


@dataclass
class _User:
    uid: str
    email: str | None
    display_name: str | None = None
    custom_claims: dict[str, Any] | None = None


class _FakeAuth:
    def __init__(self) -> None:
        self.users: dict[str, _User] = {}
        self.passwords: dict[str, str] = {}

    def get_user_by_email(self, email: str) -> _User:
        for user in self.users.values():
            if (user.email or "").lower() == email.lower():
                return user
        raise UserNotFoundError(email)

    def create_user(self, *, email: str, password: str, display_name: str | None = None) -> _User:
        if any((u.email or "").lower() == email.lower() for u in self.users.values()):
            raise RuntimeError("already exists")
        uid = f"uid-{len(self.users) + 1}"
        user = _User(uid=uid, email=email, display_name=display_name, custom_claims={})
        self.users[uid] = user
        self.passwords[uid] = password
        return user

    def set_custom_user_claims(self, uid: str, claims: dict[str, Any]) -> None:
        self.users[uid].custom_claims = dict(claims)


def test_demo_plans_cover_every_role() -> None:
    plans = demo_plans()
    assert [p.role for p in plans] == list(ROLES)
    assert all(p.email == f"{p.role}@linesight.test" for p in plans)


def test_rejects_unknown_role() -> None:
    with pytest.raises(ValueError, match="Unknown role"):
        parse_pair("x@linesight.test", "boss")


def test_creates_missing_users(monkeypatch: pytest.MonkeyPatch) -> None:
    auth = _FakeAuth()
    store = MemoryStore()
    passwords = iter(["pw-one", "pw-two"])
    results = create_accounts(
        [
            parse_pair("supervisor@linesight.test", "supervisor"),
            parse_pair("merchandiser@linesight.test", "merchandiser"),
        ],
        auth=auth,
        store=store,
        password_factory=lambda: next(passwords),
    )
    assert [r.created for r in results] == [True, True]
    assert [r.password for r in results] == ["pw-one", "pw-two"]
    assert auth.users["uid-1"].custom_claims == {"role": "supervisor"}
    profile = store.get("users", "uid-1")
    assert profile is not None
    assert profile["role"] == "supervisor"
    assert profile["email"] == "supervisor@linesight.test"


def test_leaves_existing_users(monkeypatch: pytest.MonkeyPatch) -> None:
    auth = _FakeAuth()
    store = MemoryStore()
    auth.users["uid-old"] = _User(
        uid="uid-old",
        email="inspector@linesight.test",
        display_name="Old",
        custom_claims={"role": "engineer"},
    )
    result = ensure_account(
        parse_pair("inspector@linesight.test", "inspector"),
        auth=auth,
        store=store,
        password_factory=lambda: "should-not-use",
    )
    assert result.created is False
    assert result.password is None
    assert result.uid == "uid-old"
    assert auth.users["uid-old"].custom_claims == {"role": "inspector"}
    assert store.get("users", "uid-old")["role"] == "inspector"
    assert len(auth.users) == 1


def test_dry_run_touches_nothing() -> None:
    auth = _FakeAuth()
    store = MemoryStore()
    results = create_accounts(
        demo_plans()[:2],
        auth=auth,
        store=store,
        dry_run=True,
        password_factory=lambda: "secret",
    )
    assert all(r.dry_run and r.created and r.password is None for r in results)
    assert auth.users == {}
    assert store.query("users") == []
