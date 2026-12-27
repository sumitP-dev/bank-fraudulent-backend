"""Behaviour features of one transfer, shared by the rules and the ML model.

Only facts known at the moment of the decision are used, so training cannot see the future.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import distinct, func, select
from sqlalchemy.orm import Session

from app.models import Account, Beneficiary, Device, Event, Transfer, User
from app.models.enums import AccountType, EventType, UserRole
from app.rules import thresholds as t

MAX_EVIDENCE = 50
HISTORY_WINDOW = timedelta(hours=24)


@dataclass(frozen=True)
class Velocity:
    """Counts for one account inside the velocity window, including the current transfer."""

    # Leaves out transfers to established beneficiaries.
    transfers: int
    new_beneficiaries: int


@dataclass(frozen=True)
class History:
    """What the account sent in the last 24 hours, including the current transfer."""

    transfers: int
    amount_paise: int
    beneficiaries: int
    # Transfers to beneficiaries that were not established yet.
    transfers_to_recent: int


@dataclass(frozen=True)
class TransferFeatures:
    transfer_id: str
    account_type: AccountType
    amount_paise: int
    typical_daily_amount_paise: int

    beneficiary_id: str
    beneficiary_age: timedelta
    # The newest device the maker used for this transfer. None means no device is known.
    device_id: str | None
    device_age: timedelta | None
    # The newest device used to approve. None means nobody approved.
    checker_device_age: timedelta | None

    same_user: bool
    shared_device_ids: tuple[str, ...]

    otp_event_id: str | None
    approval_event_id: str | None

    failed_auth_event_ids: tuple[str, ...]
    # None means the counters could not be read, which must lead to HOLD.
    velocity: Velocity | None
    history: History

    @property
    def is_corporate(self) -> bool:
        return self.account_type == AccountType.CORPORATE


def build_features(
    db: Session, transfer: Transfer, now: datetime, velocity: Velocity | None
) -> TransferFeatures:
    account = db.get_one(Account, transfer.account_id)
    beneficiary = db.get_one(Beneficiary, transfer.beneficiary_id)
    steps = db.execute(
        select(Event, Device, User.role)
        .join(Device, Event.device_id == Device.id)
        .join(User, Event.user_id == User.id)
        .where(
            Event.transfer_id == transfer.id,
            Event.account_id == transfer.account_id,
            Event.occurred_at <= now,
        )
        .order_by(Event.occurred_at)
    ).all()

    maker_devices: list[Device] = []
    checker_devices: list[Device] = []
    otp_event_id = approval_event_id = None
    for event, device, role in steps:
        age = now - event.occurred_at
        if event.user_id == transfer.maker_id:
            if event.type in (EventType.TRANSFER_CREATED, EventType.OTP_VERIFIED):
                maker_devices.append(device)
            if event.type == EventType.OTP_VERIFIED and age <= t.OTP_VALID_FOR:
                otp_event_id = event.id
        if event.user_id == transfer.checker_id and event.type == EventType.TRANSFER_APPROVED:
            checker_devices.append(device)
            if role == UserRole.CHECKER and age <= t.APPROVAL_VALID_FOR:
                approval_event_id = event.id

    # The newest one, so drafting on an old device and verifying on a new one hides nothing.
    device = max(maker_devices, key=lambda d: d.first_seen_at, default=None)
    checker_device = max(checker_devices, key=lambda d: d.first_seen_at, default=None)
    maker_fingerprints = {d.fingerprint for d in maker_devices}
    shared = {d.id for d in checker_devices if d.fingerprint in maker_fingerprints}

    return TransferFeatures(
        transfer_id=transfer.id,
        account_type=account.type,
        amount_paise=transfer.amount_paise,
        typical_daily_amount_paise=account.typical_daily_amount_paise,
        beneficiary_id=beneficiary.id,
        beneficiary_age=now - beneficiary.added_at,
        device_id=device.id if device else None,
        device_age=now - device.first_seen_at if device else None,
        checker_device_age=now - checker_device.first_seen_at if checker_device else None,
        same_user=transfer.maker_id == transfer.checker_id,
        shared_device_ids=tuple(sorted(shared)),
        otp_event_id=otp_event_id,
        approval_event_id=approval_event_id,
        failed_auth_event_ids=failed_auth_events(db, transfer.account_id, now),
        velocity=velocity,
        history=account_history(db, transfer.account_id, now),
    )


def account_history(db: Session, account_id: str, now: datetime) -> History:
    recent = Beneficiary.added_at > Transfer.created_at - t.ESTABLISHED_BENEFICIARY_AGE
    transfers, amount, beneficiaries, to_recent = db.execute(
        select(
            func.count(),
            func.coalesce(func.sum(Transfer.amount_paise), 0),
            func.count(distinct(Transfer.beneficiary_id)),
            func.count().filter(recent),
        )
        .select_from(Transfer)
        .join(Beneficiary, Transfer.beneficiary_id == Beneficiary.id)
        .where(
            Transfer.account_id == account_id,
            Transfer.created_at > now - HISTORY_WINDOW,
            Transfer.created_at <= now,
        )
    ).one()
    # Postgres adds up bigints as a decimal, which JSON cannot store.
    return History(transfers, int(amount), beneficiaries, to_recent)


def failed_auth_events(db: Session, account_id: str, now: datetime) -> tuple[str, ...]:
    return tuple(
        db.scalars(
            select(Event.id)
            .where(
                Event.account_id == account_id,
                Event.type.in_([EventType.LOGIN_FAILED, EventType.OTP_FAILED]),
                Event.occurred_at > now - t.FAILED_AUTH_WINDOW,
                Event.occurred_at <= now,
            )
            .order_by(Event.occurred_at.desc())
            .limit(MAX_EVIDENCE)
        )
    )
