import json
import os
import subprocess
import sys
from collections import Counter, defaultdict
from datetime import timedelta

import pytest

from app.models.enums import AccountType, EventType
from simulator.dataset import generate
from simulator.world import END, START
from tests.conftest import ROOT


@pytest.fixture(scope="session")
def world():
    return generate(42)


@pytest.fixture(scope="session")
def scenarios(world):
    """Transfers grouped by their true scenario."""
    names = {label.transfer_id: label.scenario for label in world.labels}
    grouped = defaultdict(list)
    for transfer in world.transfers:
        grouped[names[transfer.id]].append(transfer)
    return grouped


@pytest.fixture(scope="session")
def events_by_transfer(world):
    grouped = defaultdict(list)
    for event in world.events:
        grouped[event.transfer_id].append(event)
    return grouped


@pytest.fixture(scope="session")
def written(tmp_path_factory):
    """Files from two separate processes with the same seed, plus one with another seed."""
    folders = [tmp_path_factory.mktemp(name) for name in ("first", "second", "other")]
    processes = [
        subprocess.Popen(  # noqa: S603
            [sys.executable, "-m", "simulator", "--seed", seed, "--out", str(folder)],
            cwd=ROOT,
            # Different hash seeds expose any dependence on set or dict ordering.
            env={**os.environ, "PYTHONHASHSEED": hash_seed},
        )
        for folder, seed, hash_seed in zip(folders, "778", "123", strict=True)
    ]
    assert [process.wait(timeout=60) for process in processes] == [0, 0, 0]
    return [
        {str(p.relative_to(folder)): p.read_bytes() for p in sorted(folder.rglob("*.jsonl"))}
        for folder in folders
    ]


def test_same_seed_gives_identical_files(written):
    first, second, other = written
    assert len(first) == 7
    assert first == second
    assert all(first[name] != other[name] for name in first)


def test_labels_are_kept_out_of_the_detection_input(written):
    labels = written[0]["labels/labels.jsonl"].splitlines()
    names = {json.loads(line)["scenario"] for line in labels}
    for path, content in written[0].items():
        if path.startswith("input/"):
            keys = {key for line in content.splitlines() for key in json.loads(line)}
            assert not keys & {"is_fraud", "scenario", "label"}
            assert not [name for name in names if f'"{name}"'.encode() in content]


def test_the_api_never_uses_the_simulator():
    for path in (ROOT / "app").rglob("*.py"):
        assert "simulator" not in path.read_text(), path


def test_covers_thirty_days_in_utc(world):
    assert timedelta(days=30) == END - START
    assert len({transfer.created_at.date() for transfer in world.transfers}) == 30
    moments = [t.created_at for t in world.transfers] + [e.occurred_at for e in world.events]
    assert all(START <= moment < END for moment in moments)
    assert all(moment.utcoffset() == timedelta(0) for moment in moments)


def test_records_are_consistent(world):
    owner = {user.id: user.account_id for user in world.users}
    payees = {payee.id: payee for payee in world.beneficiaries}
    device_user = {device.id: device.user_id for device in world.devices}
    first_seen = {device.id: device.first_seen_at for device in world.devices}
    assert {label.transfer_id for label in world.labels} == {t.id for t in world.transfers}
    assert len({t.idempotency_key for t in world.transfers}) == len(world.transfers)
    for transfer in world.transfers:
        assert type(transfer.amount_paise) is int and transfer.amount_paise > 0
        payee = payees[transfer.beneficiary_id]
        assert payee.account_id == owner[transfer.maker_id] == transfer.account_id
        assert payee.added_at < transfer.created_at
    for event in world.events:
        assert owner[event.user_id] == event.account_id
        assert device_user[event.device_id] == event.user_id
        assert first_seen[event.device_id] <= event.occurred_at


def test_normal_traffic_includes_the_hard_cases(world, scenarios):
    added = {payee.id: payee.added_at for payee in world.beneficiaries}
    day = timedelta(days=1)

    per_run = Counter((t.account_id, t.created_at.date()) for t in scenarios["salary_day"])
    assert min(per_run.values()) > 10
    batches = Counter((t.account_id, t.created_at.date()) for t in scenarios["vendor_batch"])
    assert max(batches.values()) > 10
    assert len(scenarios["new_vendor"]) > 20
    for transfer in scenarios["new_vendor"] + scenarios["new_phone_and_vendor"]:
        assert transfer.created_at - added[transfer.beneficiary_id] < day


def test_new_phone_payments_come_from_a_device_added_that_day(world, scenarios, events_by_transfer):
    first_seen = {device.id: device.first_seen_at for device in world.devices}
    transfers = scenarios["new_phone"] + scenarios["new_phone_and_vendor"]
    assert len(transfers) > 20
    for transfer in transfers:
        created = event_of(events_by_transfer[transfer.id], EventType.TRANSFER_CREATED)
        assert transfer.created_at - first_seen[created.device_id] < timedelta(days=1)


def test_normal_transfers_are_fully_authorised(world, events_by_transfer):
    corporate = {a.id for a in world.accounts if a.type is AccountType.CORPORATE}
    normal = {label.transfer_id for label in world.labels if not label.is_fraud}
    for transfer in world.transfers:
        if transfer.id not in normal:
            continue
        events = events_by_transfer[transfer.id]
        verified = event_of(events, EventType.OTP_VERIFIED)
        assert verified.occurred_at < transfer.created_at
        if transfer.account_id in corporate:
            approved = event_of(events, EventType.TRANSFER_APPROVED)
            assert approved.user_id == transfer.checker_id != transfer.maker_id
            assert approved.device_id != verified.device_id


def event_of(events, type_):
    matches = [event for event in events if event.type is type_]
    assert len(matches) == 1
    return matches[0]
