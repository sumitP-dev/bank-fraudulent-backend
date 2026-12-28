from datetime import datetime
from functools import partial
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
    true,
)
from sqlalchemy.dialects.postgresql import INET, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, UtcDateTime, new_id, text_enum
from app.models.enums import (
    AccountType,
    AlertStatus,
    DecisionAction,
    EventType,
    InvestigationStatus,
    StaffRole,
    TransferStatus,
    UserRole,
)


def id_column(prefix: str) -> Mapped[str]:
    return mapped_column(String(64), primary_key=True, default=partial(new_id, prefix))


def created_column() -> Mapped[datetime]:
    return mapped_column(UtcDateTime, server_default=func.now())


class Account(Base):
    __tablename__ = "accounts"
    __table_args__ = (CheckConstraint("typical_daily_amount_paise >= 0", name="typical_amount"),)

    id: Mapped[str] = id_column("acc")
    type: Mapped[AccountType] = mapped_column(text_enum(AccountType, "type"))
    typical_daily_amount_paise: Mapped[int] = mapped_column(BigInteger)
    created_at: Mapped[datetime] = created_column()


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = id_column("usr")
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"), index=True)
    role: Mapped[UserRole] = mapped_column(text_enum(UserRole, "role"))


class Device(Base):
    __tablename__ = "devices"
    __table_args__ = (UniqueConstraint("user_id", "fingerprint"),)

    id: Mapped[str] = id_column("dev")
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    # The same fingerprint under two users means one shared physical device (rule R2).
    fingerprint: Mapped[str] = mapped_column(String(128), index=True)
    first_seen_at: Mapped[datetime] = mapped_column(UtcDateTime)


class Beneficiary(Base):
    __tablename__ = "beneficiaries"
    __table_args__ = (UniqueConstraint("account_id", "bank_code", "account_ref"),)

    id: Mapped[str] = id_column("ben")
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"))
    bank_code: Mapped[str] = mapped_column(String(16))
    account_ref: Mapped[str] = mapped_column(String(64))
    added_at: Mapped[datetime] = mapped_column(UtcDateTime)


class Transfer(Base):
    __tablename__ = "transfers"
    __table_args__ = (
        CheckConstraint("amount_paise > 0", name="amount_positive"),
        Index(None, "account_id", "created_at"),
    )

    id: Mapped[str] = id_column("tr")
    idempotency_key: Mapped[str] = mapped_column(String(128), unique=True)
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"))
    beneficiary_id: Mapped[str] = mapped_column(ForeignKey("beneficiaries.id"), index=True)
    amount_paise: Mapped[int] = mapped_column(BigInteger)
    maker_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    checker_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    remarks: Mapped[str] = mapped_column(String(500), default="")
    status: Mapped[TransferStatus] = mapped_column(
        text_enum(TransferStatus, "status"), default=TransferStatus.PENDING
    )
    created_at: Mapped[datetime] = created_column()


class Event(Base):
    __tablename__ = "events"
    __table_args__ = (
        Index(None, "account_id", "occurred_at"),
        Index(None, "user_id", "occurred_at"),
    )

    id: Mapped[str] = id_column("evt")
    type: Mapped[EventType] = mapped_column(text_enum(EventType, "type"))
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"))
    user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    device_id: Mapped[str | None] = mapped_column(ForeignKey("devices.id"))
    ip: Mapped[str | None] = mapped_column(INET)
    # No foreign key: OTP and approval events can arrive before the transfer is saved.
    transfer_id: Mapped[str | None] = mapped_column(String(64), index=True)
    # "metadata" is reserved by SQLAlchemy, so only the Python name differs.
    event_metadata: Mapped[dict[str, Any]] = mapped_column("metadata", JSONB, default=dict)
    occurred_at: Mapped[datetime] = mapped_column(UtcDateTime)


class Decision(Base):
    __tablename__ = "decisions"
    __table_args__ = (
        CheckConstraint("rule_score >= 0", name="rule_score"),
        CheckConstraint("ml_score BETWEEN 0 AND 1", name="ml_score"),
    )

    id: Mapped[str] = id_column("dec")
    transfer_id: Mapped[str] = mapped_column(ForeignKey("transfers.id"), unique=True)
    action: Mapped[DecisionAction] = mapped_column(text_enum(DecisionAction, "action"))
    rule_score: Mapped[int] = mapped_column(Integer)
    ml_score: Mapped[float | None] = mapped_column(Float)
    reasons: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    model_version: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = created_column()


class Alert(Base):
    __tablename__ = "alerts"
    __table_args__ = (Index(None, "status", "created_at"),)

    id: Mapped[str] = id_column("alt")
    decision_id: Mapped[str] = mapped_column(ForeignKey("decisions.id"), unique=True)
    status: Mapped[AlertStatus] = mapped_column(
        text_enum(AlertStatus, "status"), default=AlertStatus.OPEN
    )
    assigned_to: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = created_column()
    closed_at: Mapped[datetime | None] = mapped_column(UtcDateTime)


class Investigation(Base):
    __tablename__ = "investigations"

    id: Mapped[str] = id_column("inv")
    alert_id: Mapped[str] = mapped_column(ForeignKey("alerts.id"), unique=True)
    status: Mapped[InvestigationStatus] = mapped_column(
        text_enum(InvestigationStatus, "status"), default=InvestigationStatus.PENDING
    )
    summary: Mapped[str | None] = mapped_column(Text)
    evidence_ids: Mapped[list[str]] = mapped_column(JSONB, default=list)
    recommendation: Mapped[str | None] = mapped_column(Text)
    timeline: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, default=list, server_default=text("'[]'")
    )
    model: Mapped[str | None] = mapped_column(String(64))
    # Why it failed, as a short code without customer data.
    failure: Mapped[str | None] = mapped_column(String(64))
    attempts: Mapped[int] = mapped_column(Integer, default=1, server_default=text("1"))
    created_at: Mapped[datetime] = created_column()
    started_at: Mapped[datetime] = created_column()


class AuditLog(Base):
    """Append-only: a database trigger rejects UPDATE, DELETE and TRUNCATE."""

    __tablename__ = "audit_log"
    __table_args__ = (Index(None, "target", "created_at"),)

    id: Mapped[str] = id_column("aud")
    actor: Mapped[str] = mapped_column(String(64))
    action: Mapped[str] = mapped_column(String(64))
    target: Mapped[str] = mapped_column(String(64))
    details: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    created_at: Mapped[datetime] = created_column()


class Staff(Base):
    """Someone who logs in to the dashboard. Not to be confused with User, a bank customer."""

    __tablename__ = "staff"

    id: Mapped[str] = id_column("stf")
    username: Mapped[str] = mapped_column(String(32), unique=True)
    role: Mapped[StaffRole] = mapped_column(text_enum(StaffRole, "role"))
    password_hash: Mapped[str] = mapped_column(String(255))
    active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    created_at: Mapped[datetime] = created_column()


class StaffSession(Base):
    __tablename__ = "staff_sessions"

    # SHA-256 of the token in the cookie. The token itself is never saved.
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    staff_id: Mapped[str] = mapped_column(ForeignKey("staff.id"), index=True)
    created_at: Mapped[datetime] = created_column()
    expires_at: Mapped[datetime] = mapped_column(UtcDateTime)
