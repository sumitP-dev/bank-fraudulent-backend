"""Who may call what: bank systems with an API key, staff with a login session."""

from secrets import compare_digest
from typing import Annotated

from fastapi import Depends, HTTPException, Request, Security, status
from fastapi.security import APIKeyCookie, APIKeyHeader
from sqlalchemy.orm import Session

from app.clients import get_db
from app.config import Settings, get_settings
from app.models import Staff
from app.models.enums import StaffRole
from app.staff import staff_for

COOKIE = "fraud_session"

header = APIKeyHeader(name="X-API-Key", auto_error=False)
cookie = APIKeyCookie(name=COOKIE, auto_error=False)

CurrentSettings = Annotated[Settings, Depends(get_settings)]
SessionToken = Annotated[str | None, Security(cookie)]


def require_service(
    key: Annotated[str | None, Security(header)], settings: CurrentSettings
) -> None:
    expected = settings.service_api_key.get_secret_value()
    # compare_digest takes the same time wherever the first difference is.
    if not compare_digest((key or "").encode(), expected.encode()):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid API key")


def require_dashboard(request: Request, settings: CurrentSettings) -> None:
    """Changes must come from our own dashboard, not from another page open in the browser."""
    if request.method != "GET" and request.headers.get("origin") != settings.dashboard_origin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Not sent by the dashboard")


def require_staff(token: SessionToken, db: Annotated[Session, Depends(get_db)]) -> Staff:
    staff = staff_for(db, token) if token else None
    if staff is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Please log in")
    return staff


CurrentStaff = Annotated[Staff, Depends(require_staff)]


def require_admin(staff: CurrentStaff) -> Staff:
    if staff.role != StaffRole.ADMIN:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only for admins")
    return staff


CurrentAdmin = Annotated[Staff, Depends(require_admin)]
