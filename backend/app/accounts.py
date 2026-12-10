"""Create Firebase Auth accounts and matching users/{uid} profiles (issue #64)."""

from __future__ import annotations

import secrets
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from app.auth import ROLES
from app.db import now_iso

PasswordFactory = Callable[[], str]


def DEFAULT_PASSWORD_FACTORY() -> str:
    return secrets.token_urlsafe(12)


class AuthUser(Protocol):
    uid: str
    email: str | None
    display_name: str | None
    custom_claims: dict[str, Any] | None


class AuthClient(Protocol):
    def get_user_by_email(self, email: str) -> AuthUser: ...
    def create_user(self, *, email: str, password: str, display_name: str | None = None) -> AuthUser: ...
    def set_custom_user_claims(self, uid: str, claims: dict[str, Any]) -> None: ...


class UserStore(Protocol):
    def set(self, collection: str, doc_id: str, data: dict[str, Any], merge: bool = False) -> dict[str, Any]: ...


@dataclass
class AccountPlan:
    email: str
    role: str
    name: str | None = None
    line_id: str | None = None


@dataclass
class AccountResult:
    email: str
    role: str
    uid: str | None
    created: bool
    password: str | None
    dry_run: bool
    message: str


class UserNotFoundError(LookupError):
    """Raised by fakes (and matched by name for firebase_admin.auth.UserNotFoundError)."""


def demo_plans() -> list[AccountPlan]:
    """One account per role at <role>@linesight.test."""
    return [AccountPlan(email=f"{role}@linesight.test", role=role, name=role.title()) for role in ROLES]


def parse_pair(email: str, role: str, *, name: str | None = None, line_id: str | None = None) -> AccountPlan:
    if role not in ROLES:
        raise ValueError(f"Unknown role {role!r}. Choose one of: {', '.join(ROLES)}")
    return AccountPlan(email=email.strip().lower(), role=role, name=name, line_id=line_id)


def _get_user_or_none(auth: AuthClient, email: str) -> AuthUser | None:
    try:
        return auth.get_user_by_email(email)
    except Exception as exc:
        if type(exc).__name__ == "UserNotFoundError" or isinstance(exc, LookupError):
            return None
        raise


def ensure_account(
    plan: AccountPlan,
    *,
    auth: AuthClient,
    store: UserStore,
    dry_run: bool = False,
    password_factory: PasswordFactory = DEFAULT_PASSWORD_FACTORY,
) -> AccountResult:
    """Create the Auth user if missing, set the role claim, and write users/{uid}."""
    if plan.role not in ROLES:
        raise ValueError(f"Unknown role {plan.role!r}. Choose one of: {', '.join(ROLES)}")

    existing = _get_user_or_none(auth, plan.email)
    if existing is not None:
        if dry_run:
            return AccountResult(
                plan.email,
                plan.role,
                existing.uid,
                False,
                None,
                True,
                f"would update role on existing {plan.email}",
            )
        claims = {**(existing.custom_claims or {}), "role": plan.role}
        auth.set_custom_user_claims(existing.uid, claims)
        store.set(
            "users",
            existing.uid,
            {
                "name": plan.name or existing.display_name or plan.email.split("@")[0],
                "email": plan.email,
                "role": plan.role,
                "line_id": plan.line_id,
                "updated_at": now_iso(),
            },
            merge=True,
        )
        return AccountResult(plan.email, plan.role, existing.uid, False, None, False, f"updated existing {plan.email}")

    if dry_run:
        return AccountResult(plan.email, plan.role, None, True, None, True, f"would create {plan.email} as {plan.role}")

    password = password_factory()

    user = auth.create_user(email=plan.email, password=password, display_name=plan.name)
    auth.set_custom_user_claims(user.uid, {**(user.custom_claims or {}), "role": plan.role})
    store.set(
        "users",
        user.uid,
        {
            "name": plan.name or plan.email.split("@")[0],
            "email": plan.email,
            "role": plan.role,
            "line_id": plan.line_id,
            "created_at": now_iso(),
            "updated_at": now_iso(),
        },
        merge=True,
    )
    return AccountResult(plan.email, plan.role, user.uid, True, password, False, f"created {plan.email}")


def create_accounts(
    plans: Sequence[AccountPlan],
    *,
    auth: AuthClient,
    store: UserStore,
    dry_run: bool = False,
    password_factory: PasswordFactory = DEFAULT_PASSWORD_FACTORY,
) -> list[AccountResult]:
    return [
        ensure_account(plan, auth=auth, store=store, dry_run=dry_run, password_factory=password_factory)
        for plan in plans
    ]
