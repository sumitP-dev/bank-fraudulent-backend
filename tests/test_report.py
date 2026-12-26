from datetime import UTC, datetime, timedelta

import pytest

from ml.metrics import Result, join, measure
from ml.report import render, rupees

START = datetime(2026, 1, 1, tzinfo=UTC)
FRAUD, NORMAL = "B_mass_drain", "daily"


def result(n, action, scenario=NORMAL, account="acc_1", amount=100, rules=()):
    return Result(
        transfer_id=f"tr_{account}_{n}",
        account_id=account,
        created_at=START + timedelta(minutes=n),
        amount_paise=amount,
        is_fraud=scenario != NORMAL,
        scenario=scenario,
        action=action,
        rules=rules,
    )


# One account drained: two transfers leave, one is held, one more leaves, one is stepped up.
DRAIN = [
    result(n, action, FRAUD, amount=10**n)
    for n, action in enumerate(["ALLOW", "ALLOW", "HOLD", "ALLOW", "STEP_UP"])
]
UNNOTICED = [result(n, "ALLOW", FRAUD, "acc_2", amount=7) for n in range(3)]
CLEAN = [result(n, "ALLOW", account="acc_3") for n in range(8)]
FALSE_ALARMS = [
    result(8, "HOLD", account="acc_3", rules=("R4_VELOCITY",)),
    result(9, "STEP_UP", account="acc_3", rules=("R5_FAILED_AUTH",)),
]


def test_overall_numbers():
    overall = measure(DRAIN + UNNOTICED + CLEAN + FALSE_ALARMS)["overall"]
    assert overall["recall"] == 2 / 8
    assert overall["recall_hold"] == 1 / 8
    assert overall["precision"] == 2 / 4
    assert overall["false_alarm_rate"] == 2 / 10
    assert overall["false_alarms_per_day"] == 2
    assert overall["allowed_paise"] == 1 + 10 + 1000 + 21


def test_time_and_money_per_attacked_account():
    attack = measure(UNNOTICED + DRAIN)["attacks"][FRAUD]
    drained, unnoticed = sorted(attack["incidents"], key=lambda i: i["account_id"])
    assert drained["seconds_to_hold"] == 120
    assert drained["transfers_before_hold"] == 2
    assert (drained["lost_before_hold_paise"], drained["allowed_paise"]) == (11, 1011)
    assert unnoticed["seconds_to_hold"] is None and not unnoticed["noticed"]
    # Without a hold, everything that was allowed is lost.
    assert unnoticed["lost_before_hold_paise"] == unnoticed["allowed_paise"] == 21
    assert (attack["incidents_held"], attack["incidents_unnoticed"]) == (1, 1)


def test_step_up_is_noticed_but_is_not_a_hold():
    attack = measure([result(0, "STEP_UP", FRAUD)])["attacks"][FRAUD]
    assert (attack["recall"], attack["recall_hold"]) == (1, 0)
    assert attack["incidents_unnoticed"] == 0
    assert attack["incidents"][0]["lost_before_hold_paise"] == 0


def test_false_alarms_are_split_by_traffic_and_rule():
    metrics = measure(DRAIN + CLEAN + FALSE_ALARMS)
    daily = {"transfers": 10, "step_up": 1, "hold": 1, "false_alarm_rate": 0.2}
    assert metrics["normal"] == {NORMAL: daily}
    assert metrics["rules"]["R4_VELOCITY"] == {"fraud": 0, "normal": 1}


def test_nothing_flagged_gives_no_precision_instead_of_an_error():
    assert measure(CLEAN)["overall"]["precision"] is None
    assert measure(CLEAN)["overall"]["recall"] is None


def test_decisions_are_joined_with_the_right_labels(world):
    chosen = world.transfers[:50]
    decisions = {
        t.id: {"action": "HOLD", "reasons": [{"rule": "R4_VELOCITY", "detail": ""}]} for t in chosen
    }
    truth = {label.transfer_id: (label.is_fraud, label.scenario) for label in world.labels}
    results = join(world, decisions)
    assert [r.transfer_id for r in results] == [t.id for t in chosen]
    assert all((r.is_fraud, r.scenario) == truth[r.transfer_id] for r in results)
    with pytest.raises(ValueError, match="unknown"):
        join(world, {"tr_unknown": decisions[chosen[0].id]})


def test_report_states_its_limits_and_what_was_missed():
    text = render(measure(DRAIN + UNNOTICED + CLEAN + FALSE_ALARMS), seed=1)
    assert "do not predict results at a real bank" in text
    assert "6 of 8 transfers allowed" in text
    assert "no alert at all: 1 of 2" in text
    assert "Never noticed" in text and "2 min 0 s" in text


@pytest.mark.parametrize(
    ("paise", "text"),
    [(0, "₹0"), (99_900, "₹999"), (1_00_000, "₹1,000"), (1_23_45_678_00, "₹1,23,45,678")],
)
def test_indian_digit_grouping(paise, text):
    assert rupees(paise) == text
