"""Firebase Auth for the API (issue #12).

The web app signs in with Firebase Auth and sends `Authorization: Bearer <ID token>`.
The backend verifies the token and reads the `role` custom claim, set with
`backend/scripts/set_role.py`. Use the dependencies in routes:

    @router.post("/x")
    def x(user: Annotated[User, Depends(require("manager"))]): ...

401 = no or bad token. 403 = signed in, wrong role. `admin` passes every role check.
"""

from __future__ import annotations

import logging
from typing import Annotated, Literal

from fastapi import Depends, Header, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel

from app.config import settings
from app.db import Store, firebase_app, get_store

log = logging.getLogger(__name__)

# Who can sign in. supervisor / merchandiser / maintenance mostly receive alerts and read.
AuthRole = Literal["admin", "manager", "engineer", "inspector", "supervisor", "merchandiser", "maintenance"]
ROLES: tuple[str, ...] = AuthRole.__args__


class User(BaseModel):
    uid: str
    role: str | None = None
    email: str | None = None
    name: str | None = None

    @property
    def actor(self) -> str:
        """How this user appears in the audit log."""
        return f"user:{self.uid}"


def verify_token(token: str) -> dict:
    """Verify a Firebase ID token and return its claims. Tests replace this function."""
    from firebase_admin import auth

    # Allow a little clock drift: a PC a few seconds behind Google rejects fresh tokens as "used too early".
    return auth.verify_id_token(token, app=firebase_app(), clock_skew_seconds=30)


def _unauthorized(message: str) -> HTTPException:
    return HTTPException(401, detail={"message": message}, headers={"WWW-Authenticate": "Bearer"})


# Declared as a security scheme so /docs shows an "Authorize" button for pasting a token.
bearer_scheme = HTTPBearer(
    auto_error=False,
    scheme_name="Firebase ID token",
    description="Paste a Firebase ID token (get one with backend/scripts/login.py <email> --token).",
)


def current_user(
    store: Annotated[Store, Depends(get_store)],
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)] = None,
    x_dev_user: Annotated[str | None, Header(description="AUTH_MODE=dev only, e.g. u-manager")] = None,
) -> User:
    if settings.auth_mode == "dev" and x_dev_user:
        doc = store.get("users", x_dev_user)
        if not doc:
            raise _unauthorized(f"X-Dev-User '{x_dev_user}' is not in the users collection")
        return User(uid=doc["id"], role=doc.get("role"), email=doc.get("email"), name=doc.get("name"))

    token = credentials.credentials.strip() if credentials else ""
    if not token:
        raise _unauthorized("Sign in first: send Authorization: Bearer <Firebase ID token>")
    try:
        claims = verify_token(token)
    except Exception as exc:  # expired, revoked, wrong project, malformed...
        log.warning("token rejected: %s", exc)
        raise _unauthorized("Your sign-in has expired or is not valid. Sign in again.") from exc
    return User(
        uid=claims.get("uid") or claims.get("user_id") or claims["sub"],
        role=claims.get("role"),
        email=claims.get("email"),
        name=claims.get("name"),
    )


CurrentUser = Annotated[User, Depends(current_user)]


def require(*roles: str):
    """Dependency: the signed-in user must have one of `roles` (admin always passes)."""
    unknown = set(roles) - set(ROLES)
    if unknown:
        raise ValueError(f"Unknown roles: {unknown}")

    def check(user: CurrentUser) -> User:
        if user.role == "admin" or user.role in roles:
            return user
        if not user.role:
            msg = "Your account has no role yet. Ask an admin to set one."
        else:
            msg = f"This needs one of these roles: {', '.join(roles)}. You are '{user.role}'."
        raise HTTPException(403, detail={"message": msg})

    return check


# Shorthands used across routers.
Managers = Annotated[User, Depends(require("manager"))]
Inspectors = Annotated[User, Depends(require("inspector"))]
Engineers = Annotated[User, Depends(require("engineer"))]
AnyRole = Annotated[User, Depends(require(*ROLES))]
