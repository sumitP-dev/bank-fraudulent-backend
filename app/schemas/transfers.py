from typing import Annotated

from pydantic import AwareDatetime, BaseModel, Field, StringConstraints

from app.models.enums import DecisionAction
from app.schemas.common import Id, RequestModel, Text


class EvaluateRequest(RequestModel):
    transfer_id: Id
    idempotency_key: Annotated[Id, StringConstraints(min_length=8)]
    account_id: Id
    beneficiary_id: Id
    # Strict: a float or a numeric string is refused, never rounded.
    amount_paise: Annotated[int, Field(strict=True, gt=0, le=10**15)]
    maker_id: Id
    checker_id: Id | None = None
    remarks: Annotated[Text, StringConstraints(max_length=500)] = ""
    occurred_at: AwareDatetime | None = None


class ReasonOut(BaseModel):
    rule: str
    detail: str


class EvaluateResponse(BaseModel):
    transfer_id: str
    action: DecisionAction
    rule_score: int
    ml_score: float | None
    reasons: list[ReasonOut]
