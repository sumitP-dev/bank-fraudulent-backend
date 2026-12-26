from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.api.clock import decision_time
from app.api.security import CurrentSettings, require_service
from app.clients import get_db
from app.models import Beneficiary, Device, Event, User
from app.models.base import new_id
from app.models.enums import EventType
from app.schemas.events import EventIn, EventOut, NewBeneficiary, NewDevice

router = APIRouter(prefix="/v1", dependencies=[Depends(require_service)])


@router.post("/events", status_code=status.HTTP_201_CREATED)
def save_event(
    body: EventIn, db: Annotated[Session, Depends(get_db)], settings: CurrentSettings
) -> EventOut:
    at = decision_time(body.occurred_at, settings)
    if body.user_id:
        user = db.get(User, body.user_id)
        if user is None or user.account_id != body.account_id:
            raise invalid("Unknown user for this account")
    if body.type == EventType.DEVICE_ADDED:
        add_device(db, body, at)
    elif body.type == EventType.BENEFICIARY_ADDED:
        add_beneficiary(db, body, at)
    if body.device_id:
        device = db.get(Device, body.device_id)
        if device is None or device.user_id != body.user_id:
            raise invalid("Unknown device for this user")

    values = {
        "id": body.id or new_id("evt"),
        "type": body.type,
        "account_id": body.account_id,
        "user_id": body.user_id,
        "device_id": body.device_id,
        "ip": str(body.ip) if body.ip else None,
        "transfer_id": body.transfer_id,
        "event_metadata": body.metadata,
        "occurred_at": at,
    }
    inserted = db.scalar(insert(Event).values(values).on_conflict_do_nothing().returning(Event.id))
    if inserted is None:
        saved = db.get_one(Event, values["id"])
        same = ("type", "account_id", "user_id", "device_id", "transfer_id", "event_metadata")
        if any(getattr(saved, name) != values[name] for name in same):
            raise HTTPException(status.HTTP_409_CONFLICT, "Event id was used for another event")
    db.commit()
    return EventOut(id=values["id"])


def add_device(db: Session, body: EventIn, at: datetime) -> None:
    details = NewDevice.model_validate(body.metadata)
    # An existing device keeps its first_seen_at.
    db.execute(
        insert(Device)
        .values(
            id=body.device_id,
            user_id=body.user_id,
            fingerprint=details.fingerprint,
            first_seen_at=at,
        )
        .on_conflict_do_nothing()
    )
    device = db.get(Device, body.device_id)
    if device is None or (device.user_id, device.fingerprint) != (
        body.user_id,
        details.fingerprint,
    ):
        raise HTTPException(status.HTTP_409_CONFLICT, "Device is already registered differently")


def add_beneficiary(db: Session, body: EventIn, at: datetime) -> None:
    details = NewBeneficiary.model_validate(body.metadata)
    db.execute(
        insert(Beneficiary)
        .values(
            id=details.beneficiary_id,
            account_id=body.account_id,
            bank_code=details.bank_code,
            account_ref=details.account_ref,
            added_at=at,
        )
        .on_conflict_do_nothing()
    )
    saved = db.get(Beneficiary, details.beneficiary_id)
    if saved is None or (saved.account_id, saved.bank_code, saved.account_ref) != (
        body.account_id,
        details.bank_code,
        details.account_ref,
    ):
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Beneficiary is already registered differently"
        )


def invalid(message: str) -> HTTPException:
    return HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, message)
