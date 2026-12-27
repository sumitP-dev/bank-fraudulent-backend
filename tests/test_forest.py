from dataclasses import replace
from datetime import timedelta

import pytest

from app.config import get_settings
from app.decision.engine import decide
from app.features.transfer import History, Velocity
from app.features.vector import FEATURES
from app.main import create_app
from app.scoring.forest import LEAF, Forest
from app.scoring.score import load_model, score_transfer
from tests.test_rules import CLEAN


def model(**changes):
    """One split: a beneficiary younger than 24 hours is separated after one step."""
    feature = FEATURES.index("beneficiary_age_hours")
    tree = {
        "feature": [feature, LEAF, LEAF],
        "value": [24.0, 1.0, 4.0],
        "left": [1, -1, -1],
        "right": [2, -1, -1],
    }
    data = {
        "version": "test",
        "features": list(FEATURES),
        "step_up_score": 0.7,
        "unknown": -1.0,
        "usual_length": 2.0,
        "typical": [720.0] * len(FEATURES),
        "trees": [tree],
    }
    return Forest({**data, **changes})


def vector(age):
    return [age if name == "beneficiary_age_hours" else 0.0 for name in FEATURES]


@pytest.mark.parametrize(
    ("age", "score"), [(3.0, 2**-0.5), (24.0, 2**-0.5), (24.1, 0.25), (float("nan"), 2**-0.5)]
)
def test_short_paths_score_high(age, score):
    assert model().score(vector(age)) == pytest.approx(score)


def test_the_explanation_names_only_what_raised_the_score():
    assert model().explain(vector(3.0)) == ["beneficiary_age_hours"]
    assert model().explain(vector(100.0)) == []


def test_a_model_for_other_features_is_refused():
    with pytest.raises(ValueError, match="other features"):
        model(features=["amount"])


def test_the_shipped_model_loads_and_finds_a_clean_transfer_usual():
    result = score_transfer(load_model(), CLEAN)
    assert not result.unusual and result.causes == ()
    assert result.version.startswith("isolation-forest-v")


def test_the_shipped_model_finds_a_patient_attacker_unusual():
    """Everything two days old, so no rule fires, and many payments to recent beneficiaries."""
    two_days = timedelta(days=2)
    features = replace(
        CLEAN,
        beneficiary_age=two_days,
        device_age=two_days,
        checker_device_age=two_days,
        velocity=Velocity(8, 0),
        history=History(40, 200_000, 20, 40),
    )
    assert not decide(features).reasons
    result = score_transfer(load_model(), features)
    assert result.unusual and result.causes


def test_a_missing_model_stops_the_startup_unless_ml_is_off(test_env, tmp_path):
    test_env.setattr("app.scoring.score.MODEL_FILE", tmp_path / "missing.json")
    load_model.cache_clear()
    try:
        with pytest.raises(FileNotFoundError):
            create_app()
        test_env.setenv("ML_ENABLED", "false")
        get_settings.cache_clear()
        create_app()
    finally:
        load_model.cache_clear()
