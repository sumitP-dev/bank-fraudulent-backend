import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.config import Settings, get_settings
from app.main import create_app
from tests.api_helpers import DASHBOARD
from tests.conftest import TEST_ENV

EVENT = {"type": "LOGIN_FAILED", "account_id": "acc_1"}


@pytest.fixture
def client(test_env):
    # No database is reachable here, so these requests must be refused before it is needed.
    return TestClient(create_app())


@pytest.mark.parametrize("path", ["/v1/events", "/v1/transfers/evaluate"])
@pytest.mark.parametrize("key", [None, "", "wrong", "é"])
def test_bank_endpoints_need_the_service_key(client, path, key):
    headers = {} if key is None else {"X-API-Key": key.encode()}
    assert client.post(path, json={}, headers=headers).status_code == 401


def test_clients_cannot_set_the_time_outside_replay_mode(client):
    headers = {"X-API-Key": get_settings().service_api_key.get_secret_value()}
    body = {**EVENT, "occurred_at": "2020-01-01T00:00:00Z"}
    response = client.post("/v1/events", json=body, headers=headers)
    assert response.status_code == 422
    assert "replay mode" in response.text


@pytest.mark.parametrize(
    "changes",
    [
        {"REPLAY_MODE": "true"},
        {"SERVICE_API_KEY": "short"},
        {"DASHBOARD_ORIGIN": "*"},
        {"DASHBOARD_ORIGIN": "http://127.0.0.1:5173/"},
    ],
)
def test_unsafe_settings_stop_startup(test_env, changes):
    for name, value in changes.items():
        test_env.setenv(name, value)
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/v1/alerts"),
        ("GET", "/v1/alerts/alt_1"),
        ("POST", "/v1/alerts/alt_1/resolve"),
        ("GET", "/v1/metrics"),
        ("GET", "/v1/session"),
        ("GET", "/v1/staff"),
        ("GET", "/v1/audit"),
        ("POST", "/v1/staff"),
    ],
)
@pytest.mark.parametrize("key", [None, "wrong", TEST_ENV["SERVICE_API_KEY"]])
def test_the_bank_key_cannot_use_the_staff_endpoints(client, method, path, key):
    headers = DASHBOARD | ({} if key is None else {"X-API-Key": key})
    body = {"action": "RELEASE", "note": "x"}
    json = body if method == "POST" else None
    assert client.request(method, path, json=json, headers=headers).status_code == 401
