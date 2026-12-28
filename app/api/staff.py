"""For admins: staff accounts and the audit log."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.security import CurrentAdmin, require_admin, require_dashboard
from app.clients import get_db
from app.models import AuditLog, Staff
from app.schemas.common import Id
from app.schemas.staff import AuditPage, AuditRecord, NewStaff, StaffChange, StaffOut
from app.staff import end_all_sessions, hash_password

router = APIRouter(prefix="/v1", dependencies=[Depends(require_dashboard), Depends(require_admin)])
Database = Annotated[Session, Depends(get_db)]


@router.get("/staff")
def list_staff(db: Database) -> list[StaffOut]:
    return [
        StaffOut.model_validate(staff, from_attributes=True)
        for staff in db.scalars(select(Staff).order_by(Staff.username))
    ]


@router.post("/staff", status_code=status.HTTP_201_CREATED)
def add_staff(body: NewStaff, admin: CurrentAdmin, db: Database) -> StaffOut:
    actor = admin.username
    staff = Staff(
        username=body.username,
        role=body.role,
        password_hash=hash_password(body.password.get_secret_value()),
    )
    db.add(staff)
    try:
        db.flush()
    except IntegrityError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, "This username is taken") from exc
    db.add(
        AuditLog(
            actor=actor,
            action="STAFF_ADDED",
            target=staff.id,
            details={"username": staff.username, "role": staff.role},
        )
    )
    result = StaffOut.model_validate(staff, from_attributes=True)
    db.commit()
    return result


@router.post("/staff/{staff_id}")
def change_staff(staff_id: Id, body: StaffChange, admin: CurrentAdmin, db: Database) -> StaffOut:
    if staff_id == admin.id:
        # Otherwise the last admin could lock everyone out.
        raise HTTPException(status.HTTP_409_CONFLICT, "You cannot change your own account")
    staff = db.get(Staff, staff_id)
    if staff is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Staff member not found")
    if staff.active != body.active:
        staff.active = body.active
        end_all_sessions(db, staff)
        action = "STAFF_ENABLED" if body.active else "STAFF_DISABLED"
        db.add(AuditLog(actor=admin.username, action=action, target=staff.id))
    result = StaffOut.model_validate(staff, from_attributes=True)
    db.commit()
    return result


@router.get("/audit")
def list_audit_log(
    db: Database,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0, le=1_000_000)] = 0,
) -> AuditPage:
    """What people did. The system's own decisions are shown with each alert."""
    people = AuditLog.actor != "system"
    rows = db.scalars(
        select(AuditLog)
        .where(people)
        .order_by(AuditLog.created_at.desc(), AuditLog.id)
        .limit(limit)
        .offset(offset)
    )
    return AuditPage(
        total=db.scalar(select(func.count()).select_from(AuditLog).where(people)),
        items=[AuditRecord.model_validate(row, from_attributes=True) for row in rows],
    )
