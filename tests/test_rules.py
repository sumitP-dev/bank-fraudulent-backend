from dataclasses import replace
from datetime import timedelta

import pytest

from app.decision.engine import combine, decide
from app.features.transfer import History, TransferFeatures, Velocity
from app.models.enums import AccountType, DecisionAction
from app.rules import (
    r1_new_device_payee,
    r2_maker_checker,
    r3_missing_auth,
    r4_velocity,
    r5_failed_auth,
)
from app.rules.reason import Reason
from app.scoring.score import MlScore

DAY = timedelta(hours=24)
MOMENT = timedelta(microseconds=1)

# A clean corporate transfer. Each test changes only what it is about.
CLEAN = TransferFeatures(
    transfer_id="tr_1",
    account_type=AccountType.CORPORATE,
    amount_paise=10_000,
    typical_daily_amount_paise=100_000,
    beneficiary_id="ben_1",
    beneficiary_age=DAY * 30,
    device_id="dev_1",
    device_age=DAY * 30,
    checker_device_age=DAY * 30,
    same_user=False,
    shared_device_ids=(),
    otp_event_id="evt_otp",
    approval_event_id="evt_approval",
    failed_auth_event_ids=(),
    velocity=Velocity(transfers=1, new_beneficiaries=0),
    history=History(transfers=1, amount_paise=10_000, beneficiaries=1, transfers_to_recent=0),
)
RISKY = replace(CLEAN, device_age=timedelta(0), beneficiary_age=timedelta(0), amount_paise=100_000)
FIVE_FAILURES = tuple(f"evt_{n}" for n in range(5))


def test_a_clean_transfer_is_allowed():
    outcome = decide(CLEAN)
    assert (outcome.action, outcome.rule_score, outcome.reasons) == (DecisionAction.ALLOW, 0, ())


@pytest.mark.parametrize(
    ("changes", "fires"),
    [
        ({}, True),
        ({"device_age": None, "device_id": None}, True),
        ({"device_age": DAY - MOMENT}, True),
        ({"device_age": DAY}, False),
        ({"beneficiary_age": DAY - MOMENT}, True),
        ({"beneficiary_age": DAY}, False),
        ({"amount_paise": 50_001}, True),
        ({"amount_paise": 50_000}, False),
    ],
)
def test_r1_needs_new_device_new_payee_and_large_amount(changes, fires):
    reason = r1_new_device_payee.check(replace(RISKY, **changes))
    assert (reason is not None) == fires
    if reason:
        assert (reason.points, reason.hold) == (60, False)


@pytest.mark.parametrize(
    ("changes", "fires"),
    [({}, False), ({"same_user": True}, True), ({"shared_device_ids": ("dev_2",)}, True)],
)
def test_r2_same_user_or_device(changes, fires):
    reason = r2_maker_checker.check(replace(CLEAN, **changes))
    assert (reason is not None) == fires
    assert reason is None or reason.hold


@pytest.mark.parametrize(
    ("changes", "fires"),
    [
        ({}, False),
        ({"otp_event_id": None}, True),
        ({"approval_event_id": None}, True),
        ({"approval_event_id": None, "account_type": AccountType.INDIVIDUAL}, False),
        ({"otp_event_id": None, "account_type": AccountType.INDIVIDUAL}, True),
    ],
)
def test_r3_missing_otp_or_approval(changes, fires):
    reason = r3_missing_auth.check(replace(CLEAN, **changes))
    assert (reason is not None) == fires
    assert reason is None or reason.hold


@pytest.mark.parametrize(
    ("transfers", "new_beneficiaries", "fires"),
    [(10, 5, False), (11, 0, True), (6, 6, True)],
)
def test_r4_velocity_limits(transfers, new_beneficiaries, fires):
    reason = r4_velocity.check(replace(CLEAN, velocity=Velocity(transfers, new_beneficiaries)))
    assert (reason is not None) == fires
    assert reason is None or reason.hold


@pytest.mark.parametrize(("count", "fires"), [(0, False), (4, False), (5, True)])
def test_r5_failed_logins_or_otps(count, fires):
    reason = r5_failed_auth.check(replace(CLEAN, failed_auth_event_ids=FIVE_FAILURES[:count]))
    assert (reason is not None) == fires
    if reason:
        assert (reason.points, reason.evidence_ids) == (40, FIVE_FAILURES)


@pytest.mark.parametrize(
    ("points", "action"),
    [
        (0, DecisionAction.ALLOW),
        (39, DecisionAction.ALLOW),
        (40, DecisionAction.STEP_UP),
        (79, DecisionAction.STEP_UP),
        (80, DecisionAction.HOLD),
        (500, DecisionAction.HOLD),
    ],
)
def test_score_thresholds(points, action):
    outcome = combine([Reason("TEST", "test", points=points)])
    assert outcome.action is action
    assert outcome.rule_score == min(points, 100)


def test_two_weaker_signals_together_hold():
    outcome = decide(replace(RISKY, failed_auth_event_ids=FIVE_FAILURES))
    assert outcome.action is DecisionAction.HOLD
    assert [reason.rule for reason in outcome.reasons] == ["R1_NEW_DEVICE_PAYEE", "R5_FAILED_AUTH"]


def test_one_hold_rule_is_enough():
    outcome = decide(replace(CLEAN, same_user=True))
    assert (outcome.action, outcome.rule_score) == (DecisionAction.HOLD, 100)


def test_missing_counters_hold_an_otherwise_clean_transfer():
    outcome = decide(replace(CLEAN, velocity=None))
    assert outcome.action is DecisionAction.HOLD
    assert [reason.rule for reason in outcome.reasons] == ["CHECK_UNAVAILABLE"]


def test_account_type_as_plain_text_still_requires_approval():
    features = replace(CLEAN, account_type="corporate", approval_event_id=None)
    assert decide(features).action is DecisionAction.HOLD


UNUSUAL = MlScore(score=0.75, version="v", unusual=True, causes=("beneficiary_age_hours",))


def test_ml_turns_allow_into_step_up_with_a_reason():
    outcome = decide(CLEAN, UNUSUAL)
    assert (outcome.action, outcome.rule_score) == (DecisionAction.STEP_UP, 0)
    [reason] = outcome.reasons
    assert reason.rule == "ML_UNUSUAL"
    assert "0.75" in reason.detail and "beneficiary age hours" in reason.detail


@pytest.mark.parametrize(
    "features",
    [
        replace(CLEAN, failed_auth_event_ids=FIVE_FAILURES),
        RISKY,
        replace(CLEAN, same_user=True),
        replace(CLEAN, velocity=None),
    ],
)
def test_ml_never_lowers_an_action_or_changes_the_rule_score(features):
    usual = MlScore(score=0.0, version="v", unusual=False, causes=())
    alone = decide(features)
    assert decide(features, usual) == alone
    with_ml = decide(features, UNUSUAL)
    assert (with_ml.action, with_ml.rule_score) == (alone.action, alone.rule_score)
    assert with_ml.reasons[:-1] == alone.reasons
