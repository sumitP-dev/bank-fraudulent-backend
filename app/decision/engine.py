"""Combine the rules into one action."""

from dataclasses import dataclass

from app.features.transfer import TransferFeatures
from app.models.enums import DecisionAction
from app.rules import (
    r1_new_device_payee,
    r2_maker_checker,
    r3_missing_auth,
    r4_velocity,
    r5_failed_auth,
)
from app.rules import thresholds as t
from app.rules.reason import Reason

RULES = (r1_new_device_payee, r2_maker_checker, r3_missing_auth, r4_velocity, r5_failed_auth)


@dataclass(frozen=True)
class Outcome:
    action: DecisionAction
    rule_score: int
    reasons: tuple[Reason, ...]


def unavailable(what: str) -> Reason:
    """A check that could not run always holds the transfer."""
    return Reason("CHECK_UNAVAILABLE", f"{what} could not be checked", hold=True)


def decide(features: TransferFeatures) -> Outcome:
    reasons = [reason for rule in RULES if (reason := rule.check(features))]
    if features.velocity is None:
        reasons.append(unavailable("Transfer velocity"))
    return combine(reasons)


def combine(reasons: list[Reason]) -> Outcome:
    # A rule that demands a hold counts as the full score.
    if any(reason.hold for reason in reasons):
        return Outcome(DecisionAction.HOLD, t.MAX_SCORE, tuple(reasons))
    score = min(sum(reason.points for reason in reasons), t.MAX_SCORE)
    if score >= t.HOLD_SCORE:
        action = DecisionAction.HOLD
    elif score >= t.STEP_UP_SCORE:
        action = DecisionAction.STEP_UP
    else:
        action = DecisionAction.ALLOW
    return Outcome(action, score, tuple(reasons))
