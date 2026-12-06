from typing import Literal, Optional

from fastapi import APIRouter, Header, HTTPException, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from app.audit import store

router = APIRouter(prefix="/api/audit", tags=["Audit"])


class AuditUser(BaseModel):
    email: str = Field(min_length=1, max_length=320)
    name: Optional[str] = Field(default=None, max_length=200)


def audit_user(
    x_iomt_user_email: Optional[str] = Header(default=None),
    x_iomt_user_name: Optional[str] = Header(default=None),
) -> dict:
    """The signed-in user the UI sends with each collection request.

    Sign-in is still handled in the browser only, so this is what the UI says,
    not a verified identity. Missing headers are recorded as "unknown".
    """
    return {
        "email": (x_iomt_user_email or "").strip()[:320] or "unknown",
        "name": (x_iomt_user_name or "").strip()[:200] or None,
    }


@router.post("/login")
def record_login(user: AuditUser) -> dict:
    return store.record("login", user.model_dump())


@router.post("/logout")
def record_logout(user: AuditUser) -> dict:
    return store.record("logout", user.model_dump())


@router.get("/events")
def list_events(
    type: Optional[Literal["login", "logout", "collection"]] = Query(default=None),
) -> list[dict]:
    """Every recorded event, newest first. Collection events say whether their
    zip is still on disk (``package.available``)."""
    events = store.list_events(type)
    for event in events:
        package = event.get("package")
        if package is not None:
            package["available"] = store.package_path(event["id"]) is not None
            package["url"] = (
                f"{router.prefix}/events/{event['id']}/package"
                if package["available"]
                else None
            )
    return events


@router.get("/events/{event_id}/package")
def download_archived_package(event_id: str):
    event = store.get(event_id)
    path = store.package_path(event_id)
    if event is None or path is None:
        raise HTTPException(status_code=404, detail="No archived package for that event.")
    filename = (event.get("package") or {}).get("filename") or f"{event_id}.zip"
    return FileResponse(path, media_type="application/zip", filename=filename)
