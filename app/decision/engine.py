"""Combine the rules and the ML score into one action."""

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
from app.scoring.score import MlScore

RULES = (r1_new_device_payee, r2_maker_checker, r3_missing_auth, r4_velocity, r5_failed_auth)


@dataclass(frozen=True)
class Outcome:
    action: DecisionAction
    rule_score: int
    reasons: tuple[Reason, ...]


def unavailable(what: str) -> Reason:
    """A check that could not run always holds the transfer."""
    return Reason("CHECK_UNAVAILABLE", f"{what} could not be checked", hold=True)


def decide(features: TransferFeatures, ml: MlScore | None = None) -> Outcome:
    reasons = [reason for rule in RULES if (reason := rule.check(features))]
    if features.velocity is None:
        reasons.append(unavailable("Transfer velocity"))
    outcome = combine(reasons)
    return raise_action(outcome, ml) if ml and ml.unusual else outcome


def raise_action(outcome: Outcome, ml: MlScore) -> Outcome:
    """ML can turn ALLOW into STEP_UP. It can never lower an action, or hold money by itself."""
    causes = ", ".join(cause.replace("_", " ") for cause in ml.causes)
    detail = f"Unlike genuine transfers (score {ml.score:.2f}), mostly because of: {causes}"
    action = DecisionAction.STEP_UP if outcome.action == DecisionAction.ALLOW else outcome.action
    # The rule score stays as it is, so rules and ML can always be told apart.
    return Outcome(action, outcome.rule_score, (*outcome.reasons, Reason("ML_UNUSUAL", detail)))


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
