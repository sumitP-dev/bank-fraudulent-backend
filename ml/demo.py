"""python -m ml.demo

Runs scenario B, the mass drain, against the running API: an attacker takes over a simulated
company and empties it through many quick transfers. Then open the dashboard and look.

Every run invents a new company, so it can be repeated.
"""

import argparse
import secrets
from collections import Counter

import httpx
from sqlalchemy import create_engine

from app.config import OwnerSettings, get_settings
from app.models.enums import EventType
from ml.replay import EVALUATE, Step, load_reference_data, steps_by_account
from simulator.attacks import MASS_DRAIN
from simulator.dataset import generate
from simulator.world import World


def scenario_b(seed: int, transfers: int) -> tuple[World, str, list[Step]]:
    """The first transfers of one drained account, and everything the attacker did before."""
    world = generate(seed)
    drain = {label.transfer_id for label in world.labels if label.scenario == MASS_DRAIN}
    account = next(t.account_id for t in world.transfers if t.id in drain)
    stolen = [t for t in world.transfers if t.account_id == account and t.id in drain][:transfers]
    # The attack begins when the attacker's phone is registered.
    start = max(
        event.occurred_at
        for event in world.events
        if event.account_id == account
        and event.type == EventType.DEVICE_ADDED
        and event.occurred_at < stolen[0].created_at
        and event.user_id == stolen[0].maker_id
    )
    steps = steps_by_account(world, {account: (start, stolen[-1].created_at)})[account]
    # Without a time, the API uses its own clock, as it would for a real bank.
    return (
        world,
        account,
        [
            (path, {name: value for name, value in body.items() if name != "occurred_at"})
            for path, body in steps
        ],
    )


def run(client: httpx.Client, owner, transfers: int) -> tuple[str, list[str]]:
    world, account, steps = scenario_b(secrets.randbelow(10**9), transfers)
    first_event = next(e for e in world.events if e.id == steps[0][1]["id"])
    load_reference_data(owner, world, {account: first_event.occurred_at})
    actions = []
    for path, body in steps:
        response = client.post(path, json=body)
        response.raise_for_status()
        if path == EVALUATE:
            actions.append(response.json()["action"])
    return account, actions


def main() -> None:
    parser = argparse.ArgumentParser(description="Run scenario B against the running API")
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    parser.add_argument("--transfers", type=int, default=20)
    args = parser.parse_args()
    settings = get_settings()
    if settings.app_env != "development":
        raise SystemExit("The demo adds simulated data, so it only runs in development")
    headers = {"X-API-Key": settings.service_api_key.get_secret_value()}
    with httpx.Client(base_url=args.url, headers=headers, timeout=15) as client:
        account, actions = run(client, create_engine(OwnerSettings().database_url), args.transfers)
    print(f"Account {account}: {len(actions)} transfers sent")
    for action, count in Counter(actions).items():
        print(f"  {action}: {count}")


if __name__ == "__main__":
    main()
