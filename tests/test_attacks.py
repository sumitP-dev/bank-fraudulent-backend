from collections import defaultdict
from datetime import timedelta

import pytest

from app.models.enums import EventType
from simulator.attacks import ACCOUNT_TAKEOVER, AUTH_BYPASS, MASS_DRAIN, SLOW_DRAIN
from simulator.dataset import generate
from simulator.normal import add_normal_traffic
from simulator.world import World

DAY = timedelta(days=1)
TEN_MINUTES = timedelta(minutes=10)


@pytest.fixture(scope="session")
def details(world, events_by_transfer):
    """What the rules will look at: payee age, and the device used at each step."""
    payees = {payee.id: payee for payee in world.beneficiaries}
    devices = {device.id: device for device in world.devices}
    result = {}
    for transfer in world.transfers:
        events = {event.type: event for event in events_by_transfer[transfer.id]}
        approved = events.get(EventType.TRANSFER_APPROVED)
        result[transfer.id] = {
            "payee": payees[transfer.beneficiary_id],
            "maker_device": devices[events[EventType.TRANSFER_CREATED].device_id],
            "checker_device": devices[approved.device_id] if approved else None,
            "has_otp": EventType.OTP_VERIFIED in events,
        }
    return result


def by_account(transfers):
    grouped = defaultdict(list)
    for transfer in transfers:
        grouped[transfer.account_id].append(transfer)
    return grouped


def test_only_attacks_are_labelled_as_fraud(world):
    fraud = {label.scenario for label in world.labels if label.is_fraud}
    normal = {label.scenario for label in world.labels if not label.is_fraud}
    assert fraud == {ACCOUNT_TAKEOVER, MASS_DRAIN, AUTH_BYPASS, SLOW_DRAIN}
    assert not fraud & normal


def test_attacks_do_not_change_normal_traffic(world):
    normal_only = World(42)
    add_normal_traffic(normal_only)
    normal = {label.transfer_id for label in world.labels if not label.is_fraud}
    kept = [transfer for transfer in world.transfers if transfer.id in normal]
    assert kept == sorted(normal_only.transfers, key=lambda t: (t.created_at, t.id))


def test_a_uses_new_device_new_payee_and_large_amount(world, scenarios, details):
    typical = {account.id: account.typical_daily_amount_paise for account in world.accounts}
    assert len(by_account(scenarios[ACCOUNT_TAKEOVER])) == 6
    for transfer in scenarios[ACCOUNT_TAKEOVER]:
        detail = details[transfer.id]
        assert transfer.created_at - detail["maker_device"].first_seen_at < DAY
        assert transfer.created_at - detail["payee"].added_at < DAY
        assert transfer.amount_paise > typical[transfer.account_id] * 0.5


def test_b_sends_hundreds_of_transfers_to_many_banks(scenarios, details):
    waves = defaultdict(set)
    for account_id, transfers in by_account(scenarios[MASS_DRAIN]).items():
        assert len(transfers) >= 100
        assert transfers[10].created_at - transfers[0].created_at < TEN_MINUTES
        assert len({details[t.id]["payee"].bank_code for t in transfers}) >= 20
        waves[transfers[0].created_at.date()].add(account_id)
    assert sorted(len(accounts) for accounts in waves.values()) == [2, 3]


def test_c_always_breaks_otp_or_maker_checker(scenarios, details):
    seen = set()
    for transfer in scenarios[AUTH_BYPASS]:
        detail = details[transfer.id]
        checker_device = detail["checker_device"]
        broken = {
            "no_otp": not detail["has_otp"],
            "no_approval": checker_device is None,
            "same_user": transfer.checker_id == transfer.maker_id,
            "same_device": transfer.checker_id != transfer.maker_id
            and checker_device is not None
            and checker_device.fingerprint == detail["maker_device"].fingerprint,
        }
        assert sum(broken.values()) == 1, broken
        seen |= {name for name, is_broken in broken.items() if is_broken}
    assert seen == {"no_otp", "no_approval", "same_user", "same_device"}


@pytest.mark.parametrize("seed", [1, 2, 3, 42])
def test_d_stays_just_under_the_velocity_limits(seed):
    world = generate(seed)
    slow = {label.transfer_id for label in world.labels if label.scenario == SLOW_DRAIN}
    victims = {t.account_id for t in world.transfers if t.id in slow}
    added = {payee.id: payee.added_at for payee in world.beneficiaries}
    assert len(slow) == 240 and len(victims) == 2
    busiest = 0
    for account_id in victims:
        # Count the victim's genuine payments as well, as the live rule will.
        transfers = [t for t in world.transfers if t.account_id == account_id]
        for transfer in transfers:
            if transfer.id not in slow:
                continue
            start = transfer.created_at - TEN_MINUTES
            window = [t for t in transfers if start < t.created_at <= transfer.created_at]
            busiest = max(busiest, len(window))
            assert len(window) <= 10
            assert transfer.created_at - added[transfer.beneficiary_id] > DAY
        adds = sorted(p.added_at for p in world.beneficiaries if p.account_id == account_id)
        for moment in adds:
            assert sum(moment - TEN_MINUTES < other <= moment for other in adds) <= 5
    assert busiest >= 8


def test_attackers_do_not_stand_out_by_format(world):
    assert all(event.ip.startswith("10.") for event in world.events)
    fraud = {label.transfer_id for label in world.labels if label.is_fraud}
    normal_remarks = {t.remarks for t in world.transfers if t.id not in fraud}
    assert {t.remarks for t in world.transfers if t.id in fraud} <= normal_remarks
