from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import Row, func, or_, select, true
from sqlalchemy.orm import Session

from app.api.security import CurrentStaff, require_dashboard, require_staff
from app.clients import get_db
from app.models import Alert, AuditLog, Decision, Event, Investigation, Transfer
from app.models.enums import AlertStatus, DecisionAction, Severity, TransferStatus
from app.schemas.alerts import (
    AlertDetail,
    AlertPage,
    AlertSummary,
    AuditEntry,
    EventRecord,
    EvidenceReason,
    InvestigationOut,
    Metrics,
    Resolution,
    ResolveRequest,
    ResolveResponse,
    TransferOut,
)
from app.schemas.common import Id

router = APIRouter(prefix="/v1", dependencies=[Depends(require_dashboard), Depends(require_staff)])
Database = Annotated[Session, Depends(get_db)]

LEAD_UP = timedelta(hours=24)
MAX_LEAD_UP_EVENTS = 100

RESOLVED = {
    Resolution.RELEASE: (AlertStatus.RELEASED, TransferStatus.RELEASED),
    Resolution.BLOCK: (AlertStatus.BLOCKED, TransferStatus.BLOCKED),
}
FULL_ALERT = (
    select(Alert, Decision, Transfer)
    .join(Decision, Alert.decision_id == Decision.id)
    .join(Transfer, Decision.transfer_id == Transfer.id)
)


@router.get("/alerts")
def list_alerts(
    db: Database,
    status: AlertStatus | None = None,
    action: DecisionAction | None = None,
    account_id: Id | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0, le=1_000_000)] = 0,
) -> AlertPage:
    query = FULL_ALERT
    if status:
        query = query.where(Alert.status == status)
    if action:
        query = query.where(Decision.action == action)
    if account_id:
        query = query.where(Transfer.account_id == account_id)
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    rows = db.execute(query.order_by(Alert.created_at.desc(), Alert.id).limit(limit).offset(offset))
    return AlertPage(total=total, items=[AlertSummary(**summary(row)) for row in rows])


@router.get("/alerts/{alert_id}")
def get_alert(alert_id: Id, staff: CurrentStaff, db: Database) -> AlertDetail:
    row = db.execute(FULL_ALERT.where(Alert.id == alert_id)).one_or_none()
    if row is None:
        raise not_found()
    _, decision, transfer = row
    record_view(db, staff.username, alert_id, transfer.id)
    evidence = [id_ for reason in decision.reasons for id_ in reason["evidence_ids"]]
    # What led up to it: logins, new devices and new beneficiaries of the day before.
    lead_up = (
        select(Event.id)
        .where(
            Event.account_id == transfer.account_id,
            Event.transfer_id.is_(None),
            Event.occurred_at.between(transfer.created_at - LEAD_UP, transfer.created_at),
        )
        .order_by(Event.occurred_at.desc())
        .limit(MAX_LEAD_UP_EVENTS)
    )
    events = db.scalars(
        select(Event)
        .where(
            Event.account_id == transfer.account_id,
            or_(
                Event.transfer_id == transfer.id,
                Event.id.in_(evidence),
                Event.id.in_(lead_up),
            ),
        )
        .order_by(Event.occurred_at, Event.id)
    )
    investigation = db.scalar(select(Investigation).where(Investigation.alert_id == alert_id))
    history = db.scalars(
        select(AuditLog).where(AuditLog.target == transfer.id).order_by(AuditLog.created_at)
    )
    detail = AlertDetail(
        **summary(row),
        reasons=[EvidenceReason(**reason) for reason in decision.reasons],
        transfer=TransferOut.model_validate(transfer, from_attributes=True),
        events=[
            EventRecord(
                id=event.id,
                type=event.type,
                user_id=event.user_id,
                device_id=event.device_id,
                ip=str(event.ip) if event.ip else None,
                occurred_at=event.occurred_at,
            )
            for event in events
        ],
        investigation=InvestigationOut.model_validate(investigation, from_attributes=True)
        if investigation
        else None,
        history=[AuditEntry.model_validate(entry, from_attributes=True) for entry in history],
    )
    db.commit()
    return detail


def record_view(db: Session, actor: str, alert_id: str, transfer_id: str) -> None:
    """Who looked at a customer's data. Reloading the page within ten minutes is one view."""
    seen = select(AuditLog.id).where(
        AuditLog.target == transfer_id,
        AuditLog.actor == actor,
        AuditLog.action == "ALERT_VIEWED",
        AuditLog.created_at > func.now() - timedelta(minutes=10),
    )
    if db.scalar(seen.limit(1)) is None:
        db.add(
            AuditLog(
                actor=actor,
                action="ALERT_VIEWED",
                target=transfer_id,
                details={"alert_id": alert_id},
            )
        )
        db.flush()


@router.post("/alerts/{alert_id}/resolve")
def resolve_alert(
    alert_id: Id, body: ResolveRequest, staff: CurrentStaff, db: Database
) -> ResolveResponse:
    # The lock makes two analysts take turns, so only the first one resolves it.
    alert = db.scalar(select(Alert).where(Alert.id == alert_id).with_for_update())
    if alert is None:
        raise not_found()
    if alert.status != AlertStatus.OPEN:
        raise HTTPException(status.HTTP_409_CONFLICT, "Alert is already resolved")
    decision = db.get_one(Decision, alert.decision_id)
    transfer = db.get_one(Transfer, decision.transfer_id)
    alert.status, transfer.status = RESOLVED[body.action]
    alert.closed_at = datetime.now(UTC)
    db.add(
        AuditLog(
            actor=staff.username,
            action=f"ALERT_{alert.status}",
            target=transfer.id,
            details={"alert_id": alert.id, "note": body.note},
        )
    )
    result = ResolveResponse(id=alert.id, status=alert.status, transfer_status=transfer.status)
    db.commit()
    return result


@router.get("/metrics")
def get_metrics(db: Database) -> Metrics:
    decisions = dict(
        db.execute(select(Decision.action, func.count()).group_by(Decision.action)).all()
    )
    alerts = dict(db.execute(select(Alert.status, func.count()).group_by(Alert.status)).all())
    reason = func.jsonb_array_elements(Decision.reasons).table_valued("value").alias("reason")
    rule = reason.c.value.op("->>")("rule")
    rules = db.execute(
        select(rule, func.count()).select_from(Decision).join(reason, true()).group_by(rule)
    ).all()
    blocked_amount = db.scalar(
        select(func.coalesce(func.sum(Transfer.amount_paise), 0)).where(
            Transfer.status == TransferStatus.BLOCKED
        )
    )
    blocked = alerts.get(AlertStatus.BLOCKED, 0)
    reviewed = blocked + alerts.get(AlertStatus.RELEASED, 0)
    return Metrics(
        decisions={action: decisions.get(action, 0) for action in DecisionAction},
        alerts={state: alerts.get(state, 0) for state in AlertStatus},
        rules_fired=dict(sorted(tuple(row) for row in rules)),
        blocked_amount_paise=int(blocked_amount),
        alert_precision=blocked / reviewed if reviewed else None,
    )


def summary(row: Row) -> dict:
    alert, decision, transfer = row
    return {
        "id": alert.id,
        "status": alert.status,
        "severity": severity(decision),
        "created_at": alert.created_at,
        "closed_at": alert.closed_at,
        "transfer_id": transfer.id,
        "account_id": transfer.account_id,
        "amount_paise": transfer.amount_paise,
        "action": decision.action,
        "rule_score": decision.rule_score,
        "ml_score": decision.ml_score,
        "rules": [reason["rule"] for reason in decision.reasons],
    }


def severity(decision: Decision) -> Severity:
    """HIGH: held. MEDIUM: a rule asked for verification. LOW: only the ML score did."""
    if decision.action == DecisionAction.HOLD:
        return Severity.HIGH
    return Severity.MEDIUM if decision.rule_score else Severity.LOW


def not_found() -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, "Alert not found")
