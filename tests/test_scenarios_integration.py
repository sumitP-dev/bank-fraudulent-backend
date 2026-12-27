"""Replay simulated attacks through the API, in the order they happened."""

from collections import defaultdict
from datetime import timedelta

import pytest
from sqlalchemy import select

from app.models import Alert, AuditLog, Decision
from app.scoring.score import get_model, load_model
from ml.replay import EVALUATE, load_reference_data, steps_by_account
from simulator.attacks import AUTH_BYPASS, MASS_DRAIN, SLOW_DRAIN
from tests.api_helpers import Company

pytestmark = pytest.mark.integration


def replay(api, world, transfers, before=timedelta(hours=1)):
    """Send the given transfers, with everything their accounts did from some time before.

    Returns the responses for the given transfers only.
    """
    accounts = {transfer.account_id for transfer in transfers}
    start = {a: min(t.created_at for t in transfers if t.account_id == a) for a in accounts}
    end = {a: max(t.created_at for t in transfers if t.account_id == a) for a in accounts}
    start = {account: moment - before for account, moment in start.items()}

    load_reference_data(api.owner, world, start)
    steps = steps_by_account(world, {a: (start[a], end[a]) for a in accounts})
    wanted = {transfer.id for transfer in transfers}
    results = {}
    for path, body in (step for account in steps.values() for step in account):
        response = api.post(path, body)
        assert response.status_code in (200, 201), response.text
        if path == EVALUATE and body["transfer_id"] in wanted:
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


def test_d_is_stepped_up_by_the_ml_score_and_nothing_else(api, world, scenarios):
    account = scenarios[SLOW_DRAIN][0].account_id
    drain = [t for t in scenarios[SLOW_DRAIN] if t.account_id == account][:25]
    results = replay(api, world, drain, before=timedelta(hours=28))
    noticed = [r for r in results.values() if r["action"] == "STEP_UP"]
    assert len(noticed) >= 20
    assert all(rules_fired(r) == {"ML_UNUSUAL"} and r["rule_score"] == 0 for r in noticed)

    [(version, score, rule)] = api.rows(
        select(Decision.model_version, Decision.ml_score, Decision.reasons[0]["rule"].astext)
        .join(Alert)
        .where(Decision.transfer_id == noticed[0]["transfer_id"])
    )
    assert (version, score, rule) == (load_model().version, noticed[0]["ml_score"], "ML_UNUSUAL")
    [(audit,)] = api.rows(
        select(AuditLog.details).where(AuditLog.target == noticed[0]["transfer_id"])
    )
    assert (audit["model_version"], audit["ml_score"]) == (version, score)


def test_the_rules_can_decide_without_ml(api):
    api.app.dependency_overrides[get_model] = lambda: None
    try:
        company = Company(api)
        decision = company.evaluate(company.request()).json()
    finally:
        del api.app.dependency_overrides[get_model]
    assert (decision["action"], decision["ml_score"]) == ("ALLOW", None)
