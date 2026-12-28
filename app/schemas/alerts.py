from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel

from app.models.enums import (
    AlertStatus,
    DecisionAction,
    EventType,
    InvestigationStatus,
    Severity,
    TransferStatus,
)
from app.schemas.common import RequestModel, text


class AlertSummary(BaseModel):
    id: str
    status: AlertStatus
    severity: Severity
    created_at: datetime
    closed_at: datetime | None
    transfer_id: str
    account_id: str
    amount_paise: int
    action: DecisionAction
    rule_score: int
    ml_score: float | None
    rules: list[str]


class AlertPage(BaseModel):
    total: int
    items: list[AlertSummary]


class EvidenceReason(BaseModel):
    rule: str
    detail: str
    evidence_ids: list[str]


class TransferOut(BaseModel):
    id: str
    account_id: str
    beneficiary_id: str
    amount_paise: int
    maker_id: str
    checker_id: str | None
    # Written by the customer, or by an attacker. Show it as text only.
    remarks: str
    status: TransferStatus
    created_at: datetime


class EventRecord(BaseModel):
    id: str
    type: EventType
    user_id: str | None
    device_id: str | None
    ip: str | None
    occurred_at: datetime


class TimelineEntry(BaseModel):
    at: datetime
    evidence_id: str
    description: str


class InvestigationOut(BaseModel):
    """Written by an LLM. Advice only, and to be shown as plain text."""

    status: InvestigationStatus
    summary: str | None
    timeline: list[TimelineEntry]
    evidence_ids: list[str]
    recommendation: str | None
    model: str | None
    failure: str | None
    created_at: datetime


class AuditEntry(BaseModel):
    actor: str
    action: str
    details: dict[str, Any]
    created_at: datetime


class AlertDetail(AlertSummary):
    reasons: list[EvidenceReason]
    transfer: TransferOut
    events: list[EventRecord]
    investigation: InvestigationOut | None
    history: list[AuditEntry]


class Resolution(StrEnum):
    RELEASE = "RELEASE"
    BLOCK = "BLOCK"


class ResolveRequest(RequestModel):
    action: Resolution
    note: text(min_length=1, max_length=1000)


class ResolveResponse(BaseModel):
    id: str
    status: AlertStatus
    transfer_status: TransferStatus


class Metrics(BaseModel):
    decisions: dict[DecisionAction, int]
    alerts: dict[AlertStatus, int]
    rules_fired: dict[str, int]
    blocked_amount_paise: int
    # Share of reviewed alerts that an analyst blocked. None until one is reviewed.
    # Recall needs the true labels, so only the offline report can measure it.
    alert_precision: float | None
