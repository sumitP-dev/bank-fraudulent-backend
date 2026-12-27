"""The two models: an Isolation Forest baseline and XGBoost."""

from collections import Counter
from collections.abc import Callable

import numpy as np
from sklearn.ensemble import IsolationForest
from xgboost import XGBClassifier

from app.features.vector import FEATURES, to_vector
from ml.dataset import Row

SEED = 0
UNKNOWN = -1.0  # what the forest sees instead of a missing value

# Higher (1) or lower (-1) values may only ever raise the score. This keeps the model
# explainable and stops it from learning nonsense from gaps in the simulated data.
DIRECTION = {
    "amount_vs_typical_day": 1,
    "amount_24h_vs_typical_day": 1,
    "transfers_to_recent_beneficiaries_24h": 1,
    "transfers_to_recent_beneficiaries_10min": 1,
    "new_beneficiaries_10min": 1,
    "beneficiary_age_hours": -1,
    "maker_device_age_hours": -1,
    "checker_device_age_hours": -1,
    "otp_missing": 1,
    "approval_missing": 1,
    "same_maker_and_checker": 1,
    "shared_device": 1,
    "failed_logins_or_otps_30min": 1,
}

Scorer = Callable[[np.ndarray], np.ndarray]


def matrix(rows: list[Row]) -> np.ndarray:
    return np.array([to_vector(row.features) for row in rows])


def isolation_forest(rows: list[Row]) -> IsolationForest:
    """Learns what genuine transfers look like. Unusual ones score high.

    It never sees an attack, so to this model every attack is an unseen one.
    """
    forest = IsolationForest(n_estimators=200, random_state=SEED, n_jobs=4)
    forest.fit(known(matrix([row for row in rows if not row.is_fraud])))
    return forest


def unusual_scores(forest: IsolationForest) -> Scorer:
    return lambda x: -forest.score_samples(known(x))


def known(x: np.ndarray) -> np.ndarray:
    return np.nan_to_num(x, nan=UNKNOWN)


def xgboost(rows: list[Row]) -> XGBClassifier:
    """Learns from labels. The labels are used here and never reach the features."""
    model = XGBClassifier(
        n_estimators=200,
        max_depth=3,
        learning_rate=0.1,
        subsample=0.8,
        colsample_bytree=0.8,
        min_child_weight=5,
        monotone_constraints=tuple(DIRECTION.get(name, 0) for name in FEATURES),
        random_state=SEED,
        n_jobs=4,
    )
    model.fit(matrix(rows), [row.is_fraud for row in rows], sample_weight=weights(rows))
    return model


def weights(rows: list[Row]) -> list[float]:
    """Every attack type counts equally, or the mass drain's many transfers would dominate."""
    fraud = Counter(row.scenario for row in rows if row.is_fraud)
    largest = max(fraud.values(), default=1)
    return [largest / fraud[row.scenario] if row.is_fraud else 1.0 for row in rows]


def fraud_scores(model: XGBClassifier) -> Scorer:
    return lambda x: model.predict_proba(x)[:, 1]
