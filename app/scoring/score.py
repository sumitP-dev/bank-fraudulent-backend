"""The ML opinion on one transfer."""

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Annotated

from fastapi import Depends

from app.config import Settings, get_settings
from app.features.transfer import TransferFeatures
from app.features.vector import to_vector
from app.scoring.forest import Forest, load

MODEL_FILE = Path(__file__).with_name("model.json")


@dataclass(frozen=True)
class MlScore:
    score: float
    version: str
    unusual: bool
    # What raised the score most. Only filled in when the transfer is unusual.
    causes: tuple[str, ...]


def score_transfer(model: Forest, features: TransferFeatures) -> MlScore:
    vector = to_vector(features)
    score = model.score(vector)
    unusual = score >= model.step_up_score
    causes = tuple(model.explain(vector)) if unusual else ()
    return MlScore(score, model.version, unusual, causes)


@lru_cache
def load_model() -> Forest:
    return load(MODEL_FILE)


def get_model(settings: Annotated[Settings, Depends(get_settings)]) -> Forest | None:
    """None means the rules decide alone, which has to be chosen with ML_ENABLED=false."""
    return load_model() if settings.ml_enabled else None
