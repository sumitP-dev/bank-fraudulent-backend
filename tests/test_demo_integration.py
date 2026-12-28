import pytest

from ml.demo import run

pytestmark = pytest.mark.integration


def test_the_demo_is_held_and_can_be_repeated(api):
    api.client.headers.update(api.headers("service"))
    try:
        for _ in range(2):
            account, actions = run(api.client, api.owner, transfers=8)
            assert len(actions) == 8
            assert actions.index("HOLD") <= 5 and set(actions[5:]) == {"HOLD"}
            assert api.get("/v1/alerts", account_id=account, action="HOLD").json()["total"] >= 3
    finally:
        del api.client.headers["X-API-Key"]


def test_the_alert_shows_what_the_attacker_did_first(api):
    api.client.headers.update(api.headers("service"))
    try:
        account, _ = run(api.client, api.owner, transfers=8)
    finally:
        del api.client.headers["X-API-Key"]
    alert = api.get("/v1/alerts", account_id=account, action="HOLD").json()["items"][0]
    detail = api.get(f"/v1/alerts/{alert['id']}").json()
    types = [event["type"] for event in detail["events"]]
    assert "DEVICE_ADDED" in types and types.count("BENEFICIARY_ADDED") >= 5
    # Other transfers have their own alerts, so their steps are not mixed in.
    assert types.count("TRANSFER_CREATED") == 1
