import pytest
from sqlalchemy import create_engine, func, select

from app.models import Event, Transfer
from ml.metrics import join, measure
from ml.replay import EVALUATE, ReplayError, replay, send, steps_by_account
from ml.sandbox import running_api, temporary_database
from simulator.attacks import ACCOUNT_TAKEOVER
from simulator.world import END, START

pytestmark = pytest.mark.integration


def test_replay_and_measurement_end_to_end(world, scenarios):
    """The attacked individual accounts, for the whole month, through the real image."""
    people = {customer.account.id for customer in world.individuals}
    accounts = {t.account_id for t in scenarios[ACCOUNT_TAKEOVER]} & people
    expected = {t.id for t in world.transfers if t.account_id in accounts}
    with temporary_database() as database, running_api(database) as url:
        owner = create_engine(database)
        decisions = replay(url, owner, world, accounts, clients=2)
        with owner.connect() as connection:
            events = connection.scalar(select(func.count()).select_from(Event))
            transfers = connection.scalar(select(func.count()).select_from(Transfer))
        owner.dispose()
        with pytest.raises(ReplayError, match="401"):
            send(url, "wrong key", [(EVALUATE, {})])
    assert decisions.keys() == expected and transfers == len(expected)
    assert events == sum(event.account_id in accounts for event in world.events)
    attack = measure(join(world, decisions))["attacks"][ACCOUNT_TAKEOVER]
    assert attack["recall"] == 1


def test_steps_are_in_time_order_and_carry_no_labels(world):
    account = world.corporates[0].account.id
    [steps] = steps_by_account(world, {account: (START, END)}).values()
    times = [body["occurred_at"] for _, body in steps]
    assert times == sorted(times)
    names = {label.scenario for label in world.labels}
    for _, body in steps:
        assert not {"is_fraud", "scenario", "label"} & body.keys()
        assert not names & {value for value in body.values() if isinstance(value, str)}
