"""python -m simulator --seed 42 --out data/seed-42"""

import argparse
from collections import Counter
from pathlib import Path

from simulator.dataset import generate, write


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate 30 days of synthetic bank traffic")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    folder = args.out or Path("data") / f"seed-{args.seed}"

    world = generate(args.seed)
    write(world, folder)

    print(f"Wrote {folder}: {len(world.transfers)} transfers, {len(world.events)} events")
    counts = Counter((label.is_fraud, label.scenario) for label in world.labels)
    for (is_fraud, scenario), count in sorted(counts.items()):
        print(f"  {'FRAUD ' if is_fraud else 'normal'} {scenario:<22} {count}")


if __name__ == "__main__":
    main()
