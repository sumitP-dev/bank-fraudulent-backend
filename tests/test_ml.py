"""The training code, on small invented rows."""

import json
import re
from dataclasses import replace
from datetime import timedelta

import numpy as np
import pytest

from app.features.transfer import Velocity
from app.features.vector import FEATURES
from app.rules import thresholds as t
from app.scoring.forest import Forest
from ml import dataset
from ml.compare import (
    BUDGET,
    false_alarm_rate,
    flagged_by_rules,
    flagged_with_ml,
    limits,
    recall_by_attack,
    tune_rules,
    tune_threshold,
)
from ml.dataset import Row
from ml.experiment import render, run
from ml.export import export
from ml.models import isolation_forest, matrix, unusual_scores, weights, xgboost
from ml.sandbox import ROOT
from simulator.world import START
from tests.test_rules import CLEAN, FIVE_FAILURES

DAY = timedelta(days=1)


def row(scenario="daily", **changes):
    return Row(
        seed=1,
        transfer_id="tr",
        account_id="acc",
        created_at=START,
        amount_paise=1,
        is_fraud=scenario[1] == "_",
        scenario=scenario,
        features=replace(CLEAN, **changes),
    )


def genuine(count, seed=0):
    rng = np.random.default_rng(seed)
    return [
        row(amount_paise=int(a), device_age=DAY * int(d))
        for a, d in zip(rng.integers(1, 50_000, count), rng.integers(5, 60, count), strict=True)
    ]


# Two days old, so today's rules do not fire on it.
SLOW = row("D_slow_drain", device_age=2 * DAY, beneficiary_age=2 * DAY)
OPEN = row("C_auth_bypass", otp_event_id=None)


def test_training_tuning_and_test_data_never_overlap():
    seeds = [dataset.TRAIN_SEEDS, dataset.TUNE_SEEDS, dataset.TEST_SEEDS]
    assert len({s for group in seeds for s in group}) == sum(map(len, seeds))
    assert dataset.BEFORE[1] <= dataset.AFTER[0]


def test_the_exported_forest_scores_exactly_like_scikit_learn():
    rows = genuine(600)
    forest = isolation_forest(rows)
    exported = Forest(json.loads(json.dumps(export(forest, matrix(rows), 0.6))))
    x = np.random.default_rng(1).normal(0.3, 0.6, (300, len(FEATURES)))
    x[:50, 9] = np.nan
    ours = [exported.score(line) for line in x.tolist()]
    np.testing.assert_allclose(ours, unusual_scores(forest)(x), rtol=0, atol=1e-12)


def test_the_forest_never_learns_from_fraud():
    rows = genuine(300)
    with_fraud = isolation_forest([*rows, *[SLOW] * 100])
    x = matrix([*rows, SLOW])
    np.testing.assert_array_equal(
        with_fraud.score_samples(x), isolation_forest(rows).score_samples(x)
    )


def test_a_new_model_gets_a_new_version_and_the_same_model_the_same_one():
    rows = genuine(300)
    first, again = (export(isolation_forest(rows), matrix(rows), 0.6) for _ in range(2))
    other = export(isolation_forest(rows), matrix(rows), 0.7)
    assert first == again and first["version"] != other["version"]


def test_every_attack_weighs_the_same():
    given = weights([row(), *[OPEN] * 2, *[SLOW] * 6])
    assert given == [1.0, 3.0, 3.0, *[1.0] * 6]


def test_changed_limits_are_always_restored():
    with pytest.raises(RuntimeError), limits({"MAX_TRANSFERS": 1}):
        assert t.MAX_TRANSFERS == 1
        raise RuntimeError
    assert t.MAX_TRANSFERS == 10


def test_tuned_rules_catch_more_within_the_budget():
    rows = [*genuine(1000), *[SLOW] * 5, OPEN]
    assert recall_by_attack(rows, flagged_by_rules(rows)) == {"C_auth_bypass": 1, "D_slow_drain": 0}
    tuned = tune_rules(rows)
    assert tuned
    for values in tuned:
        flagged = flagged_by_rules(rows, values)
        assert recall_by_attack(rows, flagged)["D_slow_drain"] == 1
        assert false_alarm_rate(rows, flagged) <= BUDGET


def test_limits_that_cost_too_many_false_alarms_are_not_chosen():
    busy = [row(velocity=Velocity(6, 0)) for _ in range(20)]  # genuine, 2% of all
    rows = [*genuine(1000), *busy, row("B_mass_drain", velocity=Velocity(7, 0))]
    assert all(values["MAX_TRANSFERS"] == 6 for values in tune_rules(rows))


def test_the_ml_threshold_counts_the_false_alarms_of_the_rules():
    by_rules = [row(failed_auth_event_ids=FIVE_FAILURES) for _ in range(3)]
    rows = [*genuine(997), *by_rules, SLOW]

    def by_amount(x):
        return x[:, FEATURES.index("amount_vs_typical_day")]

    flagged = flagged_with_ml(rows, by_amount, tune_threshold(rows, by_amount))
    # 5 of 1,000 fit the budget, and the rules already use 3.
    assert flagged[:997].sum() == 2 and flagged[997:1000].all()


def test_ml_never_removes_an_alarm_of_the_rules():
    rows = [*genuine(50), OPEN]
    assert flagged_with_ml(rows, lambda x: np.zeros(len(x)), 1.0)[-1]


def test_the_whole_experiment_on_small_data():
    train, tune, test = ([*genuine(400, s), *[SLOW] * 20, *[OPEN] * 20] for s in range(3))
    forest = unusual_scores(isolation_forest(train))
    result = run(train, tune, test, forest)
    assert (result["normal"], result["fraud"]) == (400, 40)
    assert result["unseen"].keys() == {"C_auth_bypass", "D_slow_drain"}
    text = render(result, {"train": (0,), "tune": (1,), "test": (2,)}, "v-test")
    assert "do not predict results at a real bank" in text and "`v-test`" in text


def test_xgboost_can_only_get_more_suspicious_of_a_newer_beneficiary():
    model = xgboost([*genuine(300), *[SLOW] * 30])
    ages = [row(beneficiary_age=DAY * n) for n in range(40)]
    scores = model.predict_proba(matrix(ages))[:, 1]
    assert (np.diff(scores) <= 0).all()


def test_the_api_needs_no_training_library_and_no_pickle():
    banned = re.compile(r"^\s*(?:import|from) (sklearn|xgboost|numpy|pickle|joblib|ml)\b", re.M)
    for path in (ROOT / "app").rglob("*.py"):
        assert not banned.search(path.read_text()), path
