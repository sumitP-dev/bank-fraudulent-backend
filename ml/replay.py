"""Send simulated traffic through the real API, in the order it happened.

Every rule looks at one account only, so accounts can run in parallel without changing any
result. Within an account, the order is always kept. Labels never enter this module.
"""

import json
from collections import defaultdict
from collections.abc import Iterable
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict
from datetime import datetime
from typing import Any

import httpx
from sqlalchemy import Engine

from app.config import get_settings
from app.models import Account, Beneficiary, Device, User
from simulator.dataset import encode
from simulator.world import END, START, World

EVENTS = "/v1/events"
EVALUATE = "/v1/transfers/evaluate"

Step = tuple[str, dict[str, Any]]


class ReplayError(Exception):
    """The API did not answer properly, so any measurement would be misleading."""


def replay(url: str, owner: Engine, world: World, accounts: set[str], clients: int = 5) -> dict:
    """Replay the full month for the given accounts. Returns the response per transfer id."""
    load_reference_data(owner, world, dict.fromkeys(accounts, START))
    steps = steps_by_account(world, {account: (START, END) for account in accounts})
    # Longest first, so no process is left with a big account at the end.
    batches = sorted(steps.values(), key=len, reverse=True)
    key = get_settings().service_api_key.get_secret_value()
    decisions: dict[str, dict] = {}
    with ProcessPoolExecutor(clients) as pool:
        jobs = [pool.submit(send, url, key, batch) for batch in batches]
        for job in jobs:
            decisions |= job.result()
    return decisions


def send(url: str, key: str, steps: list[Step]) -> dict[str, dict]:
    decisions = {}
    with httpx.Client(base_url=url, headers={"X-API-Key": key}, timeout=15) as client:
        for path, body in steps:
            response = client.post(path, json=body)
            if response.status_code not in (200, 201):
                raise ReplayError(f"{path} answered {response.status_code}: {response.text}")
            if path == EVALUATE:
                decision = response.json()
                if any(r["rule"] == "CHECK_UNAVAILABLE" for r in decision["reasons"]):
                    raise ReplayError("A check could not run during the replay")
                decisions[body["transfer_id"]] = decision
    return decisions


def steps_by_account(
    world: World, periods: dict[str, tuple[datetime, datetime]]
) -> dict[str, list[Step]]:
    """Everything each account did within its period, in time order."""
    timed = defaultdict(list)
    for event in world.events:
        if in_period(periods, event.account_id, event.occurred_at):
            timed[event.account_id].append((event.occurred_at, 0, EVENTS, event_body(event)))
    for transfer in world.transfers:
        if in_period(periods, transfer.account_id, transfer.created_at):
            step = (transfer.created_at, 1, EVALUATE, transfer_body(transfer))
            timed[transfer.account_id].append(step)
    return {
        account: [(path, body) for _, _, path, body in sorted(steps, key=lambda s: s[:2])]
        for account, steps in timed.items()
    }


def in_period(periods: dict, account: str, moment: datetime) -> bool:
    return account in periods and periods[account][0] <= moment <= periods[account][1]


def load_reference_data(owner: Engine, world: World, starts: dict[str, datetime]) -> None:
    """What the bank knew before each account's start. Later devices and payees come as events."""
    account_of = {user.id: user.account_id for user in world.users}
    devices = [
        device
        for device in world.devices
        if (account := account_of[device.user_id]) in starts
        and device.first_seen_at < starts[account]
    ]
    beneficiaries = [
        payee
        for payee in world.beneficiaries
        if payee.account_id in starts and payee.added_at < starts[payee.account_id]
    ]
    insert_records(
        owner,
        [
            (Account, [account for account in world.accounts if account.id in starts]),
            (User, [user for user in world.users if user.account_id in starts]),
            (Device, devices),
            (Beneficiary, beneficiaries),
        ],
    )


def insert_records(owner: Engine, tables: Iterable[tuple[Any, list]]) -> None:
    """Bulk load with COPY, which is one stream instead of thousands of INSERTs."""
    with owner.begin() as connection, connection.connection.cursor() as cursor:
        for model, records in tables:
            if not records:
                continue
            rows = [asdict(record) for record in records]
            columns = ", ".join(rows[0])
            with cursor.copy(f"COPY {model.__tablename__} ({columns}) FROM STDIN") as copy:
                for row in rows:
                    copy.write_row(
                        [json.dumps(v) if isinstance(v, dict) else v for v in row.values()]
                    )


def event_body(event) -> dict[str, Any]:
    return json.loads(json.dumps(asdict(event), default=encode))


def transfer_body(transfer) -> dict[str, Any]:
    body = event_body(transfer)
    body["transfer_id"] = body.pop("id")
    body["occurred_at"] = body.pop("created_at")
    return body
