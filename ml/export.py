"""Write a trained Isolation Forest as JSON for app/scoring/forest.py."""

import hashlib
import json

import numpy as np
from sklearn.ensemble import IsolationForest

from app.features.vector import FEATURES
from app.scoring.forest import LEAF
from ml.models import UNKNOWN, known

# Raise this when the features or the training method change.
VERSION = 1


def export(forest: IsolationForest, genuine: np.ndarray, step_up_score: float) -> dict:
    data = {
        "features": list(FEATURES),
        "step_up_score": step_up_score,
        "unknown": UNKNOWN,
        "usual_length": usual_length(forest.max_samples_),
        "typical": np.median(known(genuine), axis=0).tolist(),
        "trees": [export_tree(tree.tree_) for tree in forest.estimators_],
    }
    # The hash makes sure two different models can never share a version.
    digest = hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()[:8]
    return {"version": f"isolation-forest-v{VERSION}-{digest}", **data}


def export_tree(tree) -> dict:
    size = tree.node_count
    depth = [0] * size
    feature, value = [LEAF] * size, [0.0] * size
    for node in range(size):  # parents always come before their children
        left, right = int(tree.children_left[node]), int(tree.children_right[node])
        if left == LEAF:
            value[node] = depth[node] + usual_length(int(tree.n_node_samples[node]))
        else:
            feature[node], value[node] = int(tree.feature[node]), float(tree.threshold[node])
            depth[left] = depth[right] = depth[node] + 1
    return {
        "feature": feature,
        "value": value,
        "left": tree.children_left.tolist(),
        "right": tree.children_right.tolist(),
    }


def usual_length(samples: int) -> float:
    """Average path length needed to separate one of this many samples."""
    if samples <= 1:
        return 0.0
    if samples == 2:
        return 1.0
    return float(2 * (np.log(samples - 1) + np.euler_gamma) - 2 * (samples - 1) / samples)
