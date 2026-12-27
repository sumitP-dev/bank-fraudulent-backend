"""An Isolation Forest, read from a JSON file and scored in plain Python.

JSON is only data. The usual pickle file could run code when loaded, and would need
scikit-learn inside the API.
"""

import json
from array import array
from dataclasses import dataclass
from math import isnan
from pathlib import Path

from app.features.vector import FEATURES

LEAF = -1


@dataclass(frozen=True)
class Tree:
    """Node 0 is the root. At a leaf, `feature` is LEAF and `value` is the path length."""

    feature: list[int]
    value: list[float]  # the threshold, or the path length at a leaf
    left: list[int]
    right: list[int]

    def path_length(self, x: list[float]) -> float:
        node = 0
        while (feature := self.feature[node]) != LEAF:
            node = self.left[node] if x[feature] <= self.value[node] else self.right[node]
        return self.value[node]


class Forest:
    def __init__(self, data: dict) -> None:
        if tuple(data["features"]) != FEATURES:
            raise ValueError("The model was trained on other features. Train it again.")
        self.version: str = data["version"]
        # Scores from here on ask for extra verification.
        self.step_up_score: float = data["step_up_score"]
        self._unknown: float = data["unknown"]
        self._usual_length: float = data["usual_length"]
        self._typical: list[float] = data["typical"]
        self._trees = [Tree(**tree) for tree in data["trees"]]

    def score(self, vector: list[float]) -> float:
        """Between 0 and 1. Unusual transfers are separated quickly, so short paths score high."""
        return self._score(self._prepare(vector))

    def explain(self, vector: list[float], count: int = 3) -> list[str]:
        """The features that raise the score most, compared with a typical genuine transfer."""
        x = self._prepare(vector)
        score = self._score(x)
        effects = [
            (score - self._score([*x[:n], typical, *x[n + 1 :]]), name)
            for n, (name, typical) in enumerate(zip(FEATURES, self._typical, strict=True))
        ]
        return [name for effect, name in sorted(effects, reverse=True)[:count] if effect > 0]

    def _prepare(self, vector: list[float]) -> list[float]:
        # Single precision, exactly as in training.
        return list(array("f", [self._unknown if isnan(v) else v for v in vector]))

    def _score(self, x: list[float]) -> float:
        average = sum(tree.path_length(x) for tree in self._trees) / len(self._trees)
        return 2 ** (-average / self._usual_length)


def load(path: Path) -> Forest:
    return Forest(json.loads(path.read_text(encoding="utf-8")))
