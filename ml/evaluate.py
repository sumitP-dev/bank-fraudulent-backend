"""python -m ml.evaluate --seed 42 [--rules-only]

Replays a simulated month through the API and writes reports/seed-42/report.md
(or reports/seed-42-rules-only/report.md).
"""

import argparse
import json
import time
from pathlib import Path

from sqlalchemy import create_engine, text

from ml.metrics import join, measure
from ml.replay import replay
from ml.report import render
from ml.sandbox import ROOT, running_api, temporary_database
from simulator.dataset import generate

API_WORKERS = 4
CLIENTS = 6


def main() -> None:
    parser = argparse.ArgumentParser(description="Measure detection on simulated traffic")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--rules-only", action="store_true", help="switch the ML score off")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    suffix = "-rules-only" if args.rules_only else ""
    folder = args.out or ROOT / "reports" / f"seed-{args.seed}{suffix}"

    started = time.monotonic()
    world = generate(args.seed)
    print(f"Replaying {len(world.events):,} events and {len(world.transfers):,} transfers...")
    with temporary_database() as database:
        owner = create_engine(database)
        with owner.begin() as connection:
            # Do not wait for the disk. Safe only because this database is thrown away.
            connection.execute(
                text(f"ALTER DATABASE {database.database} SET synchronous_commit = off")
            )
        with running_api(database, API_WORKERS, ml=not args.rules_only) as url:
            decisions = replay(url, owner, world, {a.id for a in world.accounts}, CLIENTS)
        owner.dispose()
    if len(decisions) != len(world.transfers):
        raise SystemExit("Some transfers have no decision, so no report was written")

    metrics = measure(join(world, decisions))
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "metrics.json").write_text(json.dumps(metrics, indent=2) + "\n")
    (folder / "report.md").write_text(render(metrics, args.seed, args.rules_only), encoding="utf-8")
    print(f"Wrote {folder / 'report.md'} in {time.monotonic() - started:.0f} s")


if __name__ == "__main__":
    main()
