"""Rules only against rules plus ML, with the same number of false alarms allowed.

ML can only add alarms, so comparing it with the rules as they are would always flatter it.
The rules therefore get the same chance: their limits are loosened until they use up the same
false-alarm budget. Both are set up on the tuning data and then judged once on the test data.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import timedelta
from itertools import product

import numpy as np

from app.decision.engine import decide
from app.models.enums import DecisionAction
from app.rules import r1_new_device_payee, r4_velocity, r5_failed_auth
from app.rules import thresholds as t
from ml.dataset import Row
from ml.models import Scorer, matrix

# Share of genuine transfers that may be flagged. The rules alone use about half of it.
BUDGET = 0.005

HOURS = timedelta(hours=1)
# Each limit from today's value to much stricter ones. R2 and R3 have nothing to loosen.
LIMITS = {
    r1_new_device_payee: {
        "NEW_DEVICE_AGE": [24 * HOURS, 36 * HOURS, 48 * HOURS, 72 * HOURS],
        "NEW_BENEFICIARY_AGE": [24 * HOURS, 36 * HOURS, 48 * HOURS, 72 * HOURS],
        "LARGE_AMOUNT_PERCENT": [50, 35, 20, 10, 0],
    },
    r4_velocity: {"MAX_TRANSFERS": [10, 8, 6, 5, 4, 3], "MAX_NEW_BENEFICIARIES": [5, 4, 3, 2]},
    r5_failed_auth: {"FAILED_AUTH_COUNT": [5, 4, 3]},
}


@contextmanager
def limits(values: dict) -> Iterator[None]:
    """The real rules with other thresholds, for measuring only."""
    before = {name: getattr(t, name) for name in values}
    try:
        for name, value in values.items():
            setattr(t, name, value)
        yield
    finally:
        for name, value in before.items():
            setattr(t, name, value)


def flagged_by_rules(rows: list[Row], values: dict | None = None) -> np.ndarray:
    with limits(values or {}):
        return np.array([decide(row.features).action != DecisionAction.ALLOW for row in rows])


def tune_rules(rows: list[Row]) -> list[dict]:
    """The limits that catch the most within the budget.

    Among those, only the ones using most of the budget are kept, because the ML threshold also
    uses all of it. Several can still be equally good. All are returned: they may differ a lot on
    an attack that was not in the tuning data, and picking one would hide that.
    """
    kinds = [row.scenario if row.is_fraud else "" for row in rows]
    attacks = sorted({*kinds} - {""})
    # One column of weights per kind, so a sum over the flagged rows gives each rate.
    masks = np.array([[kind == name for name in ["", *attacks]] for kind in kinds])
    share = masks / masks.sum(axis=0)
    fixed = flagged_by_rules(rows)
    options = [
        [(values, fires(rule, rows, values)) for values in combinations(grid)]
        for rule, grid in LIMITS.items()
    ]
    best, best_score = [], (-1.0, 0.0)
    for choice in product(*options):
        flagged = np.logical_or.reduce([fixed, *(fired for _, fired in choice)])
        alarms, *recalls = share[flagged].sum(axis=0)
        score = (round(float(np.mean(recalls)), 9), round(float(alarms), 9))
        if alarms > BUDGET or score < best_score:
            continue
        if score > best_score:
            best, best_score = [], score
        best.append({name: value for values, _ in choice for name, value in values.items()})
    return best


def combinations(grid: dict) -> list[dict]:
    return [dict(zip(grid, values, strict=True)) for values in product(*grid.values())]


def fires(rule, rows: list[Row], values: dict) -> np.ndarray:
    # Each of these rules alone is enough to flag a transfer.
    with limits(values):
        return np.array([rule.check(row.features) is not None for row in rows])


def tune_threshold(rows: list[Row], scorer: Scorer, budget: float = BUDGET) -> float:
    """The lowest score that may raise an alarm, so that rules and ML together fit the budget."""
    by_rules = flagged_by_rules(rows)
    fraud = np.array([row.is_fraud for row in rows])
    allowed = int(budget * (~fraud).sum()) - int((by_rules & ~fraud).sum())
    scores = np.sort(scorer(matrix(rows))[~fraud & ~by_rules])[::-1]
    # Just above the first genuine transfer that no longer fits.
    return float(np.nextafter(scores[max(allowed, 0)], np.inf))


def flagged_with_ml(rows: list[Row], scorer: Scorer, threshold: float) -> np.ndarray:
    return flagged_by_rules(rows) | (scorer(matrix(rows)) >= threshold)


def false_alarm_rate(rows: list[Row], flagged: np.ndarray) -> float:
    return float(flagged[[not row.is_fraud for row in rows]].mean())


def recall_by_attack(rows: list[Row], flagged: np.ndarray) -> dict[str, float]:
    scenarios = np.array([row.scenario if row.is_fraud else "" for row in rows])
    return {name: float(flagged[scenarios == name].mean()) for name in sorted({*scenarios} - {""})}
