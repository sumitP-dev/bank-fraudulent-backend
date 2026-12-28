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
