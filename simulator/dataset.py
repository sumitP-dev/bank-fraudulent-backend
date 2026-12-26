"""Build a dataset and write it to disk, with the labels kept apart from the inputs."""

import json
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Any

from simulator.attacks import add_attacks
from simulator.normal import add_normal_traffic
from simulator.world import World


def generate(seed: int) -> World:
    world = World(seed)
    add_normal_traffic(world)
    add_attacks(world)
    # By time only, so the order says nothing about which transfers are fraud.
    world.events.sort(key=lambda event: (event.occurred_at, event.id))
    world.transfers.sort(key=lambda transfer: (transfer.created_at, transfer.id))
    world.labels.sort(key=lambda label: label.transfer_id)
    world.devices.sort(key=lambda device: (device.first_seen_at, device.id))
    world.beneficiaries.sort(key=lambda payee: (payee.added_at, payee.id))
    return world


def write(world: World, folder: Path) -> None:
    inputs, labels = folder / "input", folder / "labels"
    inputs.mkdir(parents=True, exist_ok=True)
    labels.mkdir(parents=True, exist_ok=True)
    for name in ("accounts", "users", "devices", "beneficiaries", "events", "transfers"):
        write_jsonl(inputs / f"{name}.jsonl", getattr(world, name))
    write_jsonl(labels / "labels.jsonl", world.labels)


def write_jsonl(path: Path, rows: list[Any]) -> None:
    with path.open("w", encoding="utf-8", newline="\n") as file:
        for row in rows:
            file.write(json.dumps(asdict(row), default=encode, separators=(",", ":")) + "\n")


def encode(value: Any) -> str:
    if isinstance(value, datetime):
        return value.isoformat()
    raise TypeError(f"cannot encode {type(value)}")
