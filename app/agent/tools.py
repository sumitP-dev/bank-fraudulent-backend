"""The four read-only tools.

They are tied to one alert and its account. The LLM cannot name another alert or customer, and
the database user behind them can only read.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from app.agent.masking import Masker, UnknownAlias, safe_remarks
from app.models import Account, Alert, Beneficiary, Decision, Device, Event, Transfer, User
from app.models.enums import EventType

MAX_ROWS = 40
HISTORY_DAYS = 7
RELATED = timedelta(hours=24)


class NoInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class DeviceInput(NoInput):
    device: str = Field(description="A device name from an earlier result, for example device_1")


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    input: type[BaseModel]


TOOLS = (
    Tool(
        "get_alert",
        "The alert under investigation: the transfer, the decision with the rules that fired and "
        "their evidence, the account, the beneficiary, and each step of authorising the transfer. "
        "Call this first.",
        NoInput,
    ),
    Tool(
        "get_account_history",
        f"What happened on the account in the {HISTORY_DAYS} days before the transfer: failed "
        "logins and OTPs, new devices, new beneficiaries, and daily totals of transfers.",
        NoInput,
    ),
    Tool(
        "get_device_history",
        "One device: when it was first seen, whose it is, whether another person uses the same "
        "physical device, and its latest events before the transfer.",
        DeviceInput,
    ),
    Tool(
        "get_related_transfers",
        "Other transfers of the same account within 24 hours before or after this one, with the "
        "decision on each.",
        NoInput,
    ),
)


class ToolError(Exception):
    """The LLM asked for something impossible. It is told so and may go on."""


class CaseTools:
    def __init__(self, engine: Engine, alert_id: str, masker: Masker) -> None:
        self._engine = engine
        self._alert_id = alert_id
        self._m = masker
        self._run: dict[str, Callable[..., dict]] = {
            "get_alert": self.get_alert,
            "get_account_history": self.get_account_history,
            "get_device_history": self.get_device_history,
            "get_related_transfers": self.get_related_transfers,
        }

    def call(self, name: str, arguments: Any) -> dict:
        tool = next((tool for tool in TOOLS if tool.name == name), None)
        if tool is None:
            raise ToolError("There is no such tool")
        try:
            values = tool.input.model_validate(arguments)
        except ValidationError as exc:
            raise ToolError(f"Invalid input: {exc.error_count()} errors") from exc
        with Session(self._engine) as db:
            return self._run[name](db, **values.model_dump())

    def get_alert(self, db: Session) -> dict:
        m = self._m
        transfer, decision = self._case(db)
        alert_status = db.scalar(select(Alert.status).where(Alert.id == self._alert_id))
        account = db.execute(
            select(Account.type, Account.typical_daily_amount_paise).where(
                Account.id == transfer.account_id
            )
        ).one()
        steps = db.execute(
            events_of(transfer.account_id)
            .where(Event.transfer_id == transfer.id)
            .order_by(Event.occurred_at)
            .limit(MAX_ROWS)
        ).all()
        evidence = [id_ for reason in decision.reasons for id_ in reason["evidence_ids"]]
        # Evidence is a mix of events, devices and beneficiaries. Only what exists gets a name.
        names = self._names_of(db, transfer.account_id, evidence)
        return {
            "alert_status": alert_status,
            "decision": {
                "action": decision.action,
                "rule_score": decision.rule_score,
                "ml_score": decision.ml_score,
                "reasons": [
                    {
                        "rule": reason["rule"],
                        "detail": reason["detail"],
                        "evidence": [names[i] for i in reason["evidence_ids"] if i in names],
                    }
                    for reason in decision.reasons
                ],
            },
            "account": {
                "account": m.alias("account", transfer.account_id),
                "type": account.type,
                "typical_daily_amount_rupees": rupees(account.typical_daily_amount_paise),
            },
            "transfer": {
                **self._transfer(transfer),
                "maker": m.alias("user", transfer.maker_id),
                "checker": m.alias("user", transfer.checker_id),
                "customer_remarks": safe_remarks(transfer.remarks),
            },
            "beneficiary": self._beneficiary(db, transfer),
            "authorisation_steps": [self._event(event) for event in steps],
            # Stated outright: small models get this wrong when they must compare the steps.
            "maker_and_checker_used_the_same_physical_device": same_device(steps),
        }

    def get_account_history(self, db: Session) -> dict:
        transfer, _ = self._case(db)
        since = transfer.created_at - timedelta(days=HISTORY_DAYS)
        types = [
            EventType.LOGIN_FAILED,
            EventType.OTP_FAILED,
            EventType.DEVICE_ADDED,
            EventType.BENEFICIARY_ADDED,
        ]
        window = (Event.occurred_at > since, Event.occurred_at <= transfer.created_at)
        events = db.execute(
            events_of(transfer.account_id)
            .where(*window, Event.type.in_(types))
            .order_by(Event.occurred_at.desc())
            .limit(MAX_ROWS)
        ).all()
        counts = db.execute(
            select(Event.type, func.count())
            .where(Event.account_id == transfer.account_id, *window)
            .group_by(Event.type)
        ).all()
        day = func.date(func.timezone("UTC", Transfer.created_at))
        days = db.execute(
            select(
                day,
                func.count(),
                func.sum(Transfer.amount_paise),
                func.count(Transfer.beneficiary_id.distinct()),
            )
            .where(
                Transfer.account_id == transfer.account_id,
                Transfer.created_at > since,
                Transfer.created_at <= transfer.created_at,
            )
            .group_by(day)
            .order_by(day)
        ).all()
        return {
            "period_days": HISTORY_DAYS,
            "event_counts": {type_: count for type_, count in counts},
            "notable_events_newest_first": [self._event(event) for event in events],
            "transfers_per_day": [
                {
                    "day_utc": str(date),
                    "transfers": count,
                    "total_rupees": rupees(int(amount)),
                    "beneficiaries": beneficiaries,
                }
                for date, count, amount, beneficiaries in days
            ],
        }

    def get_device_history(self, db: Session, device: str) -> dict:
        m = self._m
        transfer, _ = self._case(db)
        try:
            device_id = m.real(device) if device.startswith("device_") else None
        except UnknownAlias:
            device_id = None
        found = db.execute(
            select(Device.id, Device.user_id, Device.fingerprint, Device.first_seen_at)
            .join(User, Device.user_id == User.id)
            .where(Device.id == device_id, User.account_id == transfer.account_id)
        ).one_or_none()
        if found is None:
            raise ToolError("Unknown device. Use a device name from an earlier result.")
        sharing = db.scalars(
            select(Device.user_id)
            .join(User, Device.user_id == User.id)
            .where(
                Device.fingerprint == found.fingerprint,
                Device.user_id != found.user_id,
                User.account_id == transfer.account_id,
            )
        ).all()
        events = db.execute(
            events_of(transfer.account_id)
            .where(Event.device_id == device_id, Event.occurred_at <= transfer.created_at)
            .order_by(Event.occurred_at.desc())
            .limit(MAX_ROWS)
        ).all()
        return {
            "device": m.alias("device", found.id, found.first_seen_at),
            "user": m.alias("user", found.user_id),
            "first_seen_at": iso(found.first_seen_at),
            "age_hours_at_transfer": hours(transfer.created_at - found.first_seen_at),
            "same_physical_device_also_used_by": [m.alias("user", user) for user in sharing],
            "events_newest_first": [self._event(event) for event in events],
        }

    def get_related_transfers(self, db: Session) -> dict:
        transfer, _ = self._case(db)
        near = (
            Transfer.account_id == transfer.account_id,
            Transfer.id != transfer.id,
            Transfer.created_at >= transfer.created_at - RELATED,
            Transfer.created_at <= transfer.created_at + RELATED,
        )
        total, amount, beneficiaries = db.execute(
            select(
                func.count(),
                func.coalesce(func.sum(Transfer.amount_paise), 0),
                func.count(Transfer.beneficiary_id.distinct()),
            ).where(*near)
        ).one()
        distance = func.abs(func.extract("epoch", Transfer.created_at - transfer.created_at))
        rows = db.execute(
            select(*TRANSFER, Decision.action, Beneficiary.added_at)
            .join(Beneficiary, Transfer.beneficiary_id == Beneficiary.id)
            .outerjoin(Decision, Decision.transfer_id == Transfer.id)
            .where(*near)
            .order_by(distance)
            .limit(MAX_ROWS)
        ).all()
        return {
            "total": total,
            "total_rupees": rupees(int(amount)),
            "different_beneficiaries": beneficiaries,
            "shown": len(rows),
            "closest_in_time": [
                {
                    **self._transfer(row),
                    "decision": row.action,
                    "beneficiary_age_hours": hours(row.created_at - row.added_at),
                }
                for row in sorted(rows, key=lambda row: row.created_at)
            ],
        }

    def _case(self, db: Session):
        """The transfer and decision behind the alert."""
        transfer = db.execute(
            select(*TRANSFER, Transfer.maker_id, Transfer.checker_id, Transfer.remarks)
            .join(Decision, Decision.transfer_id == Transfer.id)
            .join(Alert, Alert.decision_id == Decision.id)
            .where(Alert.id == self._alert_id)
        ).one()
        decision = db.execute(
            select(Decision.action, Decision.rule_score, Decision.ml_score, Decision.reasons).where(
                Decision.transfer_id == transfer.id
            )
        ).one()
        return transfer, decision

    def _names_of(self, db: Session, account_id: str, ids: list[str]) -> dict[str, str]:
        found = {
            "event": select(Event.id, Event.occurred_at).where(
                Event.id.in_(ids), Event.account_id == account_id
            ),
            "device": select(Device.id, Device.first_seen_at)
            .join(User, Device.user_id == User.id)
            .where(Device.id.in_(ids), User.account_id == account_id),
            "beneficiary": select(Beneficiary.id, Beneficiary.added_at).where(
                Beneficiary.id.in_(ids), Beneficiary.account_id == account_id
            ),
        }
        return {
            id_: self._m.alias(kind, id_, at)
            for kind, query in found.items()
            for id_, at in db.execute(query.order_by(query.selected_columns[1]))
        }

    def _transfer(self, row) -> dict:
        return {
            "transfer": self._m.alias("transfer", row.id, row.created_at),
            "at": iso(row.created_at),
            "amount_rupees": rupees(row.amount_paise),
            "beneficiary": self._m.alias("beneficiary", row.beneficiary_id),
            "status": row.status,
        }

    def _beneficiary(self, db: Session, transfer) -> dict:
        row = db.execute(
            select(Beneficiary.bank_code, Beneficiary.added_at).where(
                Beneficiary.id == transfer.beneficiary_id
            )
        ).one()
        return {
            "beneficiary": self._m.alias("beneficiary", transfer.beneficiary_id, row.added_at),
            "bank": self._m.alias("bank", row.bank_code),
            "added_at": iso(row.added_at),
            "age_hours_at_transfer": hours(transfer.created_at - row.added_at),
        }

    def _event(self, row) -> dict:
        m = self._m
        return {
            "event": m.alias("event", row.id, row.occurred_at),
            "type": row.type,
            "at": iso(row.occurred_at),
            "user": m.alias("user", row.user_id),
            "device": m.alias("device", row.device_id, row.first_seen_at),
            "device_first_seen_at": iso(row.first_seen_at),
            "ip": m.alias("ip", str(row.ip) if row.ip else None),
        }


# Named columns only: the database user may not read the others.
TRANSFER = (
    Transfer.id,
    Transfer.account_id,
    Transfer.beneficiary_id,
    Transfer.amount_paise,
    Transfer.status,
    Transfer.created_at,
)


def events_of(account_id: str):
    return (
        select(
            Event.id,
            Event.type,
            Event.occurred_at,
            Event.user_id,
            Event.device_id,
            Event.ip,
            Device.first_seen_at,
            Device.fingerprint,
        )
        .outerjoin(Device, Event.device_id == Device.id)
        .where(Event.account_id == account_id)
    )


def same_device(steps) -> bool | None:
    """None if one of the two steps is missing or has no known device."""
    created = {s.fingerprint for s in steps if s.type == EventType.TRANSFER_CREATED}
    approved = {s.fingerprint for s in steps if s.type == EventType.TRANSFER_APPROVED}
    if None in created | approved or not created or not approved:
        return None
    return bool(created & approved)


def rupees(paise: int) -> str:
    return f"{paise // 100}.{paise % 100:02d}"


def hours(age: timedelta) -> float:
    return round(age.total_seconds() / 3600, 1)


def iso(moment: datetime | None) -> str | None:
    return moment.isoformat(timespec="seconds") if moment else None
