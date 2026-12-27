"""python -m ml.train

Trains both models, compares them with the rules and writes:
- ml/artifacts/<version>.json, the model
- reports/ml/report.md and metrics.json, the comparison

Nothing goes live by itself. To use the new model, copy it to app/scoring/model.json.
"""

import json
import time

from ml.compare import tune_threshold
from ml.dataset import AFTER, BEFORE, TEST_SEEDS, TRAIN_SEEDS, TUNE_SEEDS, Row, build
from ml.experiment import render, run
from ml.export import export
from ml.models import isolation_forest, matrix, unusual_scores
from ml.sandbox import ROOT


def main() -> None:
    started = time.monotonic()
    print("Computing features for 17 simulated months, about 3 minutes...")
    rows = build(
        [(seed, BEFORE) for seed in TRAIN_SEEDS + TUNE_SEEDS]
        + [(seed, AFTER) for seed in TEST_SEEDS]
    )
    first, second = len(TRAIN_SEEDS), len(TRAIN_SEEDS + TUNE_SEEDS)
    model, result = train(join(rows[:first]), join(rows[first:second]), join(rows[second:]))

    artifact = ROOT / "ml" / "artifacts" / f"{model['version']}.json"
    artifact.parent.mkdir(parents=True, exist_ok=True)
    artifact.write_text(json.dumps(model, separators=(",", ":")) + "\n", encoding="utf-8")

    folder = ROOT / "reports" / "ml"
    folder.mkdir(parents=True, exist_ok=True)
    seeds = {"train": TRAIN_SEEDS, "tune": TUNE_SEEDS, "test": TEST_SEEDS}
    (folder / "metrics.json").write_text(json.dumps(result, indent=2) + "\n")
    (folder / "report.md").write_text(render(result, seeds, model["version"]), encoding="utf-8")
    print(f"Wrote {artifact} and {folder / 'report.md'} in {time.monotonic() - started:.0f} s")


def join(parts: list[list[Row]]) -> list[Row]:
    return [row for part in parts for row in part]


def train(train_rows: list[Row], tune_rows: list[Row], test_rows: list[Row]) -> tuple[dict, dict]:
    forest = isolation_forest(train_rows)
    scorer = unusual_scores(forest)
    genuine = matrix([row for row in train_rows if not row.is_fraud])
    model = export(forest, genuine, tune_threshold(tune_rows, scorer))
    return model, run(train_rows, tune_rows, test_rows, scorer)


if __name__ == "__main__":
    main()
