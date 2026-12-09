"""GET /auth/me: who the backend thinks you are (the web app uses it after sign-in)."""

from fastapi import APIRouter

from app.auth import CurrentUser

router = APIRouter(prefix="/auth", tags=["auth"])


@router.get("/me")
def me(user: CurrentUser) -> dict:
    return {**user.model_dump(), "has_role": bool(user.role)}
