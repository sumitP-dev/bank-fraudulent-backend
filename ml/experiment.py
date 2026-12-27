"""The Phase 4 question: do rules plus ML beat rules alone at the same false-alarm rate?"""

import numpy as np

from ml.compare import (
    BUDGET,
    false_alarm_rate,
    flagged_by_rules,
    flagged_with_ml,
    recall_by_attack,
    tune_rules,
    tune_threshold,
)
from ml.dataset import Row
from ml.models import Scorer, fraud_scores, xgboost
from ml.report import ATTACKS, percent, table

RULES, TUNED = "Rules as they are", "Rules, limits tuned"
FOREST, BOOST = "Rules + Isolation Forest", "Rules + XGBoost"


def run(train: list[Row], tune: list[Row], test: list[Row], forest: Scorer) -> dict:
    """Everything is set up on train and tune. The test rows are only measured."""
    names = sorted({row.scenario for row in test if row.is_fraud})
    forest_flags = flagged_with_ml(test, forest, tune_threshold(tune, forest))
    known = {
        RULES: measure(test, [flagged_by_rules(test)]),
        TUNED: measure(test, tuned_flags(tune, test)),
        FOREST: measure(test, [forest_flags]),
        BOOST: measure(test, [boost_flags(train, tune, test)]),
    }
    unseen = {}
    for name in names:
        # Neither the training nor the tuning may know this attack exists.
        seen_train, seen_tune = (
            [row for row in rows if row.scenario != name] for rows in (train, tune)
        )
        unseen[name] = {
            RULES: known[RULES]["recall"][name],
            TUNED: measure(test, tuned_flags(seen_tune, test))["recall"][name],
            # Never trained or tuned on any attack, so nothing changes.
            FOREST: known[FOREST]["recall"][name],
            BOOST: measure(test, [boost_flags(seen_train, seen_tune, test)])["recall"][name],
        }
    fraud = sum(row.is_fraud for row in test)
    return {"normal": len(test) - fraud, "fraud": fraud, "known": known, "unseen": unseen}


def tuned_flags(tune: list[Row], test: list[Row]) -> list[np.ndarray]:
    return [flagged_by_rules(test, limits) for limits in tune_rules(tune)]


def boost_flags(train: list[Row], tune: list[Row], test: list[Row]) -> np.ndarray:
    scorer = fraud_scores(xgboost(train))
    return flagged_with_ml(test, scorer, tune_threshold(tune, scorer))


def measure(rows: list[Row], variants: list[np.ndarray]) -> dict:
    """Lowest, average and highest over equally good variants. Usually there is only one."""
    recalls = [recall_by_attack(rows, flagged) for flagged in variants]
    return {
        "variants": len(variants),
        "false_alarm_rate": spread([false_alarm_rate(rows, flagged) for flagged in variants]),
        "recall": {name: spread([recall[name] for recall in recalls]) for name in recalls[0]},
    }


def spread(values: list[float]) -> list[float]:
    return [round(float(f(values)), 6) for f in (np.min, np.mean, np.max)]


def show(values: list[float]) -> str:
    low, average, high = (f"{value:.2%}" for value in values)
    return average if low == high else f"{average} on average ({low} to {high})"


def render(result: dict, seeds: dict[str, tuple[int, ...]], version: str) -> str:
    known, unseen = result["known"], result["unseen"]
    systems = [RULES, TUNED, FOREST, BOOST]
    return (
        "\n\n".join(
            [
                "# Rules only against rules plus ML",
                "**These numbers come from synthetic data and do not predict results at a real "
                "bank.** The attacks and the genuine traffic were both invented for this project.",
                f"Model `{version}`. Trained on seeds {seeds['train']} and tuned on seeds "
                f"{seeds['tune']}, days 1 to 16 only. Tested once on seeds {seeds['test']}, days "
                f"17 to 30: {result['normal']:,} genuine and {result['fraud']:,} fraudulent "
                "transfers, all from accounts never seen in training.",
                f"Every system except the first was allowed to flag up to {percent(BUDGET)} of the "
                "genuine tuning transfers. ML can only add alarms, so the rules got the same "
                "budget: their limits were loosened to use it. Where several limits were equally "
                "good, the range over all of them is shown.",
                "## Every kind of attack was known beforehand",
                table(
                    ["System", "False alarms", *(ATTACKS[name] for name in unseen)],
                    [
                        [
                            system,
                            show(known[system]["false_alarm_rate"]),
                            *(show(known[system]["recall"][name]) for name in unseen),
                        ]
                        for system in systems
                    ],
                ),
                "## The attack was never seen before",
                "Each row leaves one attack out of training and tuning, then measures how much of "
                "it is caught. The Isolation Forest learns from genuine transfers only, so every "
                "attack is unseen to it. Attacks A, B and C say little here, because the rules "
                "already catch them.",
                table(
                    ["Unseen attack", *systems],
                    [
                        [ATTACKS[name], *(show(unseen[name][system]) for system in systems)]
                        for name in unseen
                    ],
                ),
            ]
        )
        + "\n"
    )
