"""Evaluate one transfer and save the decision, its alert and an audit entry together."""

import logging
from dataclasses import asdict
from datetime import datetime, timedelta
from typing import Any

from redis.exceptions import RedisError
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.decision.engine import Outcome, decide
from app.features.transfer import TransferFeatures, Velocity, build_features
from app.features.velocity import VelocityCounter, highest, saved_velocity
from app.models import Account, Alert, AuditLog, Beneficiary, Decision, Transfer, User
from app.models.enums import DecisionAction, TransferStatus
from app.schemas.transfers import EvaluateRequest
from app.scoring.forest import Forest
from app.scoring.score import MlScore, score_transfer

logger = logging.getLogger(__name__)

STATUS = {
    DecisionAction.ALLOW: TransferStatus.ALLOWED,
    DecisionAction.STEP_UP: TransferStatus.STEP_UP,
    DecisionAction.HOLD: TransferStatus.HELD,
}
# What a retry must repeat exactly.
REQUEST_FIELDS = (
    "account_id",
    "beneficiary_id",
    "amount_paise",
    "maker_id",
    "checker_id",
    "remarks",
)


class InvalidTransfer(Exception):
    """The request names people or a beneficiary that do not belong to the account."""


class IdempotencyConflict(Exception):
    """The key or transfer id was already used for a different request."""


def evaluate(
    db: Session,
    counter: VelocityCounter,
    model: Forest | None,
    request: EvaluateRequest,
    now: datetime,
) -> Decision:
    if saved := find_decision(db, request):
        return saved
    check_ownership(db, request)

    # The unique key decides which of several identical parallel requests goes first.
    # The others wait here until it commits, then return its decision.
    values = {name: getattr(request, name) for name in REQUEST_FIELDS}
    inserted = db.scalar(
        insert(Transfer)
        .values(
            id=request.transfer_id,
            idempotency_key=request.idempotency_key,
            status=TransferStatus.PENDING,
            created_at=now,
            **values,
        )
        .on_conflict_do_nothing()
        .returning(Transfer.id)
    )
    if inserted is None:
        if saved := find_decision(db, request):
            return saved
        raise IdempotencyConflict("Transfer id was already used with another key")

    transfer = db.get_one(Transfer, request.transfer_id)
    features = build_features(db, transfer, now, count_velocity(db, counter, transfer, now))
    ml = score_transfer(model, features) if model else None
    outcome = decide(features, ml)
    decision = save(db, transfer, features, outcome, ml, now)
    db.commit()
    return decision


def find_decision(db: Session, request: EvaluateRequest) -> Decision | None:
    row = db.execute(
        select(Transfer, Decision)
        .join(Decision, Decision.transfer_id == Transfer.id)
        .where(Transfer.idempotency_key == request.idempotency_key)
    ).one_or_none()
    if row is None:
        return None
    transfer, decision = row
    if transfer.id != request.transfer_id or any(
        getattr(transfer, name) != getattr(request, name) for name in REQUEST_FIELDS
    ):
        raise IdempotencyConflict("Idempotency key was already used for a different transfer")
    return decision


def check_ownership(db: Session, request: EvaluateRequest) -> None:
    if db.get(Account, request.account_id) is None:
        raise InvalidTransfer("Unknown account")
    beneficiary = db.get(Beneficiary, request.beneficiary_id)
    if beneficiary is None or beneficiary.account_id != request.account_id:
        raise InvalidTransfer("Unknown beneficiary for this account")
    people = {request.maker_id, request.checker_id} - {None}
    known = db.scalars(
        select(User.id).where(User.id.in_(people), User.account_id == request.account_id)
    )
    if set(known) != people:
        raise InvalidTransfer("Unknown maker or checker for this account")


def count_velocity(
    db: Session, counter: VelocityCounter, transfer: Transfer, now: datetime
) -> Velocity | None:
    beneficiary = db.get_one(Beneficiary, transfer.beneficiary_id)
    try:
        counted = counter.record(transfer, now, now - beneficiary.added_at)
    except RedisError as exc:
        logger.error("Velocity check failed: %s", type(exc).__name__)
        return None
    return highest(counted, saved_velocity(db, transfer.account_id, now))


def save(
    db: Session,
    transfer: Transfer,
    features: TransferFeatures,
    outcome: Outcome,
    ml: MlScore | None,
    now: datetime,
) -> Decision:
    transfer.status = STATUS[outcome.action]
    decision = Decision(
        transfer_id=transfer.id,
        action=outcome.action,
        rule_score=outcome.rule_score,
        ml_score=ml.score if ml else None,
        model_version=ml.version if ml else None,
        reasons=[
            {"rule": r.rule, "detail": r.detail, "evidence_ids": list(r.evidence_ids)}
            for r in outcome.reasons
        ],
        created_at=now,
    )
    db.add(decision)
    db.flush()
    if outcome.action != DecisionAction.ALLOW:
        db.add(Alert(decision_id=decision.id, created_at=now))
    db.add(
        AuditLog(
            actor="system",
            action="TRANSFER_EVALUATED",
            target=transfer.id,
            details={
                "action": outcome.action,
                "rule_score": outcome.rule_score,
                "ml_score": decision.ml_score,
                "model_version": decision.model_version,
                "rules": [reason.rule for reason in outcome.reasons],
                "features": snapshot(features),
            },
        )
    )
    return decision


def snapshot(features: TransferFeatures) -> dict[str, Any]:
    """What the decision was based on, ready for JSON."""
    return {name: to_json(value) for name, value in asdict(features).items()}


def to_json(value: Any) -> Any:
    return value.total_seconds() if isinstance(value, timedelta) else value
