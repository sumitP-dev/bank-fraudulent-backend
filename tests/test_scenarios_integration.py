"""Replay simulated attacks through the API, in the order they happened."""

from collections import defaultdict
from datetime import timedelta

import pytest

from app.models import Account, Beneficiary, Device, User
from simulator.attacks import AUTH_BYPASS, MASS_DRAIN
from tests.api_helpers import event_body, transfer_body
from tests.test_simulator_integration import insert_records

pytestmark = pytest.mark.integration


def replay(api, world, transfers):
    """Send the given transfers, with everything their accounts did from an hour before.

    Returns the responses for the given transfers only.
    """
    accounts = {transfer.account_id for transfer in transfers}
    start = {a: min(t.created_at for t in transfers if t.account_id == a) for a in accounts}
    end = {a: max(t.created_at for t in transfers if t.account_id == a) for a in accounts}
    start = {account: moment - timedelta(hours=1) for account, moment in start.items()}

    def in_range(account, moment):
        return account in accounts and start[account] <= moment <= end[account]

    users = {user.id: user.account_id for user in world.users if user.account_id in accounts}
    insert_records(
        api.owner,
        [
            (Account, [a for a in world.accounts if a.id in accounts]),
            (User, [u for u in world.users if u.id in users]),
            (
                Device,
                [
                    d
                    for d in world.devices
                    if d.user_id in users and d.first_seen_at < start[users[d.user_id]]
                ],
            ),
            (
                Beneficiary,
                [
                    b
                    for b in world.beneficiaries
                    if b.account_id in accounts and b.added_at < start[b.account_id]
                ],
            ),
        ],
    )
    steps = [
        (event.occurred_at, 0, "/v1/events", event_body(event))
        for event in world.events
        if in_range(event.account_id, event.occurred_at)
    ] + [
        (transfer.created_at, 1, "/v1/transfers/evaluate", transfer_body(transfer))
        for transfer in world.transfers
        if in_range(transfer.account_id, transfer.created_at)
    ]
    wanted = {transfer.id for transfer in transfers}
    results = {}
    for _, _, path, body in sorted(steps, key=lambda step: step[:2]):
        response = api.post(path, body)
        assert response.status_code in (200, 201), response.text
        if body.get("transfer_id") in wanted and path.endswith("evaluate"):
            results[body["transfer_id"]] = response.json()
    assert results.keys() == wanted
    return results


def rules_fired(result):
    return {reason["rule"] for reason in result["reasons"]}


def test_b_is_held_by_the_eleventh_transfer_and_stays_held(api, world, scenarios):
    by_account = defaultdict(list)
    for transfer in scenarios[MASS_DRAIN]:
        by_account[transfer.account_id].append(transfer)
    first = {account: transfers[:20] for account, transfers in by_account.items()}
    results = replay(api, world, [t for transfers in first.values() for t in transfers])
    for transfers in first.values():
        actions = [results[transfer.id]["action"] for transfer in transfers]
        assert actions.index("HOLD") <= 10
        assert set(actions[10:]) == {"HOLD"}
        # Held by the velocity rule itself, not because a check failed.
        for transfer in transfers[10:]:
            assert "R4_VELOCITY" in rules_fired(results[transfer.id])
        assert not any("CHECK_UNAVAILABLE" in rules_fired(r) for r in results.values())


def test_c_is_always_held(api, world, scenarios):
    results = replay(api, world, scenarios[AUTH_BYPASS])
    assert len(results) >= 8
    for result in results.values():
        assert result["action"] == "HOLD"
        assert rules_fired(result) & {"R2_MAKER_CHECKER", "R3_MISSING_AUTH"}
