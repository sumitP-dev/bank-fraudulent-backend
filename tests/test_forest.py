import pytest

from app.features.vector import FEATURES
from app.scoring.forest import LEAF, Forest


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
