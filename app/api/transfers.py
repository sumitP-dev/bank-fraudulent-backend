import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import Engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError
from sqlalchemy.orm import Session

from app.api.clock import decision_time
from app.api.security import CurrentSettings, require_service
from app.clients import get_engine
from app.decision.engine import combine, unavailable
from app.decision.service import IdempotencyConflict, InvalidTransfer, evaluate
from app.features.velocity import VelocityCounter, get_velocity_counter
from app.schemas.transfers import EvaluateRequest, EvaluateResponse, ReasonOut
from app.scoring.forest import Forest
from app.scoring.score import get_model

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/v1", dependencies=[Depends(require_service)])


@router.post("/transfers/evaluate")
def evaluate_transfer(
    body: EvaluateRequest,
    engine: Annotated[Engine, Depends(get_engine)],
    counter: Annotated[VelocityCounter, Depends(get_velocity_counter)],
    model: Annotated[Forest | None, Depends(get_model)],
    settings: CurrentSettings,
) -> EvaluateResponse:
    now = decision_time(body.occurred_at, settings)
    try:
        with Session(engine) as db:
            decision = evaluate(db, counter, model, body, now)
            return EvaluateResponse(
                transfer_id=decision.transfer_id,
                action=decision.action,
                rule_score=decision.rule_score,
                ml_score=decision.ml_score,
                reasons=[ReasonOut(**pick(reason)) for reason in decision.reasons],
            )
    except InvalidTransfer as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    except IdempotencyConflict as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    except (OperationalError, PoolTimeoutError) as exc:
        # An outage. The message can include connection details, so log only the type.
        logger.error("Evaluation failed: %s", type(exc).__name__)
    except Exception:
        # A bug. Still hold, but log everything needed to fix it.
        logger.exception("Evaluation failed")
    return hold_unchecked(body.transfer_id)


def hold_unchecked(transfer_id: str) -> EvaluateResponse:
    """Nothing was saved, so a retry with the same key is evaluated properly."""
    outcome = combine([unavailable("The transfer")])
    return EvaluateResponse(
        transfer_id=transfer_id,
        action=outcome.action,
        rule_score=outcome.rule_score,
        ml_score=None,
        reasons=[ReasonOut(rule=r.rule, detail=r.detail) for r in outcome.reasons],
    )


def pick(reason: dict) -> dict:
    return {"rule": reason["rule"], "detail": reason["detail"]}
