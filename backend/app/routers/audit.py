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
        return docs[:limit]
    return store.query("audit_log", order_by="-created_at", limit=limit)
