"""Styles and their operations, shared by time study, line planning and quality.

GET /styles                         anyone with a role: id, name and buyer of every style
GET /styles/{style_id}/operations   anyone with a role; operations in line order
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from app.auth import AnyRole
from app.db import Doc
from app.routers import StoreDep

router = APIRouter(prefix="/styles", tags=["styles"])


@router.get("")
def list_styles(store: StoreDep, user: AnyRole) -> list[dict]:
    keep = ("id", "name", "buyer", "sizes")
    return [{k: s.get(k) for k in keep} for s in sorted(store.query("styles"), key=lambda s: s["id"])]


@router.get("/{style_id}/operations")
def list_operations(style_id: str, store: StoreDep, user: AnyRole) -> list[Doc]:
    if not store.get("styles", style_id):
        raise HTTPException(404, detail={"message": f"Style {style_id} not found"})
    operations = store.query("operations", where=[("style_id", "==", style_id)])
    return sorted(operations, key=lambda o: o.get("sequence", 0))
