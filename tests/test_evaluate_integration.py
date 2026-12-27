from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from redis import Redis
from redis.backoff import NoBackoff
from redis.retry import Retry
from sqlalchemy import create_engine, func, select

from app.clients import get_engine
from app.features.velocity import VelocityCounter, get_velocity_counter
from app.models import Alert, AuditLog, Beneficiary, Decision, Event, Transfer
from tests.api_helpers import NOW, Company

pytestmark = pytest.mark.integration


# Old enough not to be new, but not established, so every transfer counts towards the limit.
RECENT = timedelta(days=10)


def rules(response):
    return [reason["rule"] for reason in response.json()["reasons"]]


def test_clean_transfer_is_allowed_and_recorded(api):
    company = Company(api)
    body = company.request()
    response = company.evaluate(body)
    assert response.status_code == 200
    score = response.json()["ml_score"]
    assert 0 < score < 0.6
    assert response.json() == {
        "transfer_id": body["transfer_id"],
        "action": "ALLOW",
        "rule_score": 0,
        "ml_score": score,
        "reasons": [],
    }
    transfer = body["transfer_id"]
    assert api.rows(select(Transfer.status).where(Transfer.id == transfer)) == [("ALLOWED",)]
    [(audit,)] = api.rows(select(AuditLog.details).where(AuditLog.target == transfer))
    assert audit["action"] == "ALLOW"
    assert audit["features"]["velocity"] == {"transfers": 0, "new_beneficiaries": 0}
    assert not api.rows(select(Alert.id).join(Decision).where(Decision.transfer_id == transfer))


def test_unapproved_transfer_is_held_with_an_alert(api):
    company = Company(api)
    body = company.request(authorise=False)
    response = company.evaluate(body)
    assert response.json()["action"] == "HOLD"
    assert rules(response) == ["R3_MISSING_AUTH"]
    alerts = api.rows(
        select(Alert.status).join(Decision).where(Decision.transfer_id == body["transfer_id"])
    )
    assert alerts == [("OPEN",)]


def test_failed_logins_lead_to_step_up(api):
    company = Company(api)
    for _ in range(5):
        assert company.event("LOGIN_FAILED", NOW - timedelta(minutes=5)).status_code == 201
    response = company.evaluate(company.request())
    assert (response.json()["action"], rules(response)) == ("STEP_UP", ["R5_FAILED_AUTH"])


def test_same_key_returns_the_same_decision_and_is_not_counted_twice(api):
    company = Company(api, payee_age=RECENT)
    body = company.request()
    with ThreadPoolExecutor(20) as pool:
        responses = list(pool.map(company.evaluate, [body] * 20))
    assert {response.status_code for response in responses} == {200}
    assert len({response.text for response in responses}) == 1
    assert responses[0].json()["action"] == "ALLOW"
    count = select(func.count()).select_from(Transfer).where(Transfer.account_id == company.account)
    assert api.rows(count) == [(1,)]

    # Nine more still fit under the limit of ten, so the retries used up nothing.
    actions = [company.evaluate(company.request()).json()["action"] for _ in range(10)]
    assert actions == ["ALLOW"] * 9 + ["HOLD"]


def test_reusing_a_key_or_transfer_id_for_something_else_is_refused(api):
    company = Company(api)
    body = company.request()
    assert company.evaluate(body).status_code == 200
    assert company.evaluate({**body, "amount_paise": 999}).status_code == 409
    assert company.evaluate({**body, "idempotency_key": "another-key"}).status_code == 409


def test_fifty_parallel_transfers_cannot_bypass_the_limit(api):
    company = Company(api, payee_age=RECENT)
    # Slightly different times, sent newest first, which is the hardest order to count.
    bodies = [company.request(at=NOW - timedelta(milliseconds=n)) for n in range(50)]
    with ThreadPoolExecutor(50) as pool:
        responses = list(pool.map(company.evaluate, bodies))
    actions = [response.json()["action"] for response in responses]
    assert (actions.count("ALLOW"), actions.count("HOLD")) == (10, 40)
    held = [response for response in responses if response.json()["action"] == "HOLD"]
    assert all(rules(response) == ["R4_VELOCITY"] for response in held)


def test_transfers_to_established_beneficiaries_do_not_count(api):
    # A salary run. The accepted cost: an attacker paying only these is not caught by R4.
    company = Company(api)
    actions = [company.evaluate(company.request()).json()["action"] for _ in range(15)]
    assert actions == ["ALLOW"] * 15


def test_established_beneficiaries_do_not_hide_a_drain(api):
    company = Company(api, payee_age=RECENT)
    established = f"{company.payees[0]}_old"
    api.add(
        Beneficiary(
            id=established,
            account_id=company.account,
            bank_code="BANK01",
            account_ref="old",
            added_at=NOW - timedelta(days=60),
        )
    )
    actions = []
    for _ in range(10):
        actions.append(company.evaluate(company.request()).json()["action"])
        mixed_in = company.request(beneficiary_id=established)
        actions.append(company.evaluate(mixed_in).json()["action"])
    assert actions == ["ALLOW"] * 20
    assert rules(company.evaluate(company.request())) == ["R4_VELOCITY"]
    # Once over the limit, everything from the account is held, whoever is paid.
    assert rules(company.evaluate(company.request(beneficiary_id=established))) == ["R4_VELOCITY"]


@pytest.mark.parametrize(
    ("age", "last"),
    [(timedelta(days=30), "ALLOW"), (timedelta(days=30, microseconds=-1), "HOLD")],
)
@pytest.mark.parametrize("redis_data", ["kept", "lost"])
def test_a_beneficiary_is_established_after_thirty_days(api, age, last, redis_data):
    company = Company(api, payee_age=age)
    for _ in range(10):
        assert company.evaluate(company.request()).json()["action"] == "ALLOW"
    if redis_data == "lost":
        redis = api.app.dependency_overrides[get_velocity_counter]()._record.registered_client
        for key in redis.scan_iter(match=f"test-*{company.account}*"):
            redis.delete(key)
    assert company.evaluate(company.request()).json()["action"] == last


def test_sixth_new_beneficiary_is_held_and_the_window_moves_on(api):
    company = Company(api, payees=6, payee_age=timedelta(hours=2))
    responses = [company.evaluate(company.request(payee=payee)) for payee in range(6)]
    # The ML score may ask for verification earlier, but only R4 holds, and only the sixth.
    assert ["R4_VELOCITY" in rules(r) for r in responses] == [False] * 5 + [True]
    assert [r.json()["action"] == "HOLD" for r in responses] == [False] * 5 + [True]
    later = company.request(at=NOW + timedelta(minutes=10))
    assert company.evaluate(later).json()["action"] == "ALLOW"


def test_losing_the_redis_data_does_not_reset_the_limit(api):
    company = Company(api, payee_age=RECENT)
    for _ in range(10):
        assert company.evaluate(company.request()).json()["action"] == "ALLOW"
    counter = api.app.dependency_overrides[get_velocity_counter]()
    empty = VelocityCounter(counter._record.registered_client, prefix=counter._prefix + "-new")
    api.app.dependency_overrides[get_velocity_counter] = lambda: empty
    try:
        assert rules(company.evaluate(company.request())) == ["R4_VELOCITY"]
    finally:
        api.app.dependency_overrides[get_velocity_counter] = lambda: counter


def test_redis_outage_holds(api):
    company = Company(api)
    body = company.request()
    working = api.app.dependency_overrides[get_velocity_counter]
    # No retries, like the real client.
    unreachable = Redis(host="127.0.0.1", port=1, retry=Retry(NoBackoff(), 0))
    broken = VelocityCounter(unreachable, prefix="test")
    api.app.dependency_overrides[get_velocity_counter] = lambda: broken
    try:
        response = company.evaluate(body)
    finally:
        api.app.dependency_overrides[get_velocity_counter] = working
    assert (response.status_code, response.json()["action"]) == (200, "HOLD")
    assert rules(response) == ["CHECK_UNAVAILABLE"]


def test_database_outage_holds_and_the_retry_is_evaluated(api):
    company = Company(api)
    body = company.request()
    broken = create_engine("postgresql+psycopg://x:x@127.0.0.1:1/x")
    api.app.dependency_overrides[get_engine] = lambda: broken
    try:
        response = company.evaluate(body)
    finally:
        del api.app.dependency_overrides[get_engine]
    assert (response.status_code, response.json()["action"]) == (200, "HOLD")
    assert "127.0.0.1" not in response.text
    assert company.evaluate(body).json()["action"] == "ALLOW"


@pytest.mark.parametrize(
    "changes",
    [
        {"amount_paise": 100.0},
        {"amount_paise": "100"},
        {"amount_paise": 0},
        {"amount_paise": -5},
        {"amount_paise": True},
        {"remarks": "bad\u0000text"},
        {"remarks": "x" * 501},
        {"is_fraud": False},
        {"beneficiary_id": "ben_unknown"},
        {"maker_id": "usr_unknown"},
        {"checker_id": "usr_unknown"},
        {"account_id": "acc_unknown"},
        {"occurred_at": "2026-01-01T00:00:00"},
    ],
)
def test_bad_requests_are_refused(api, changes):
    company = Company(api)
    assert company.evaluate(company.request(authorise=False, **changes)).status_code == 422


def test_people_and_payees_of_another_account_are_refused(api):
    company, other = Company(api), Company(api)
    for changes in (
        {"beneficiary_id": other.payees[0]},
        {"maker_id": other.maker},
        {"checker_id": other.checker},
    ):
        body = company.request(authorise=False, **changes)
        assert company.evaluate(body).status_code == 422
    assert company.event("LOGIN_OK", user_id=other.maker).status_code == 422
    assert company.event("LOGIN_OK", device_id=other.maker_device).status_code == 422


def test_an_existing_device_or_payee_cannot_be_registered_again_with_changes(api):
    company = Company(api)
    device = {"device_id": company.maker_device, "metadata": {"fingerprint": "changed"}}
    assert company.event("DEVICE_ADDED", **device).status_code == 409
    payee = {"beneficiary_id": company.payees[0], "bank_code": "BANK09", "account_ref": "0"}
    assert company.event("BENEFICIARY_ADDED", metadata=payee).status_code == 409
    assert company.event("DEVICE_ADDED", device_id="dev_x").status_code == 422


def test_retrying_an_event_saves_it_once(api):
    company = Company(api)
    first = company.event("LOGIN_FAILED", id="evt_retry")
    assert [first.status_code, company.event("LOGIN_FAILED", id="evt_retry").status_code] == [
        201,
        201,
    ]
    assert company.event("LOGIN_OK", id="evt_retry").status_code == 409
    assert len(api.rows(select(Event.id).where(Event.account_id == company.account))) == 1
