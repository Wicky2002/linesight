"""GET /audit: the audit log for the UI (managers and admins)."""

from typing import Annotated

from fastapi import APIRouter, Query

from app.auth import Managers
from app.routers import StoreDep

router = APIRouter(prefix="/audit", tags=["audit"])


@router.get("")
def list_audit(
    store: StoreDep,
    user: Managers,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    action: str | None = None,
    target: str | None = None,
    date: Annotated[str | None, Query(pattern=r"^\d{4}-\d{2}-\d{2}$")] = None,
) -> list[dict]:
    """Newest first. Filter by exact action (e.g. quality.check), target id, or factory day."""
    where = []
    if action:
        where.append(("action", "==", action))
    if target:
        where.append(("target", "==", target))
    if date:
        where.append(("date", "==", date))
    if where:
        # Filter in Firestore, sort here: avoids needing a composite index per filter.
        docs = store.query("audit_log", where=where)
        docs.sort(key=lambda d: d.get("created_at", ""), reverse=True)
        return _with_names(store, docs[:limit])
    return _with_names(store, store.query("audit_log", order_by="-created_at", limit=limit))


def _with_names(store, docs: list[dict]) -> list[dict]:
    """Add actor_name for people ("user:u-qi" -> their display name), so the UI never shows raw ids."""
    names: dict[str, str | None] = {}
    out = []
    for d in docs:
        actor = str(d.get("actor", ""))
        if actor.startswith("user:"):
            uid = actor[5:]
            if uid not in names:
                u = store.get("users", uid)
                names[uid] = (u or {}).get("name") or (u or {}).get("display_name")
            if names[uid]:
                d = {**d, "actor_name": names[uid]}
        out.append(d)
    return out
