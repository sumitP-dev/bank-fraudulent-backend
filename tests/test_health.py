from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient
from redis.exceptions import ConnectionError as RedisConnectionError
from sqlalchemy.exc import OperationalError

from app.clients import get_engine, get_redis
from app.main import create_app


@pytest.fixture
def stack(test_env):
    app = create_app()
    engine, redis = MagicMock(), MagicMock()
    app.dependency_overrides[get_engine] = lambda: engine
    app.dependency_overrides[get_redis] = lambda: redis
    return TestClient(app), engine, redis


def test_health_ok(stack):
    client, _, _ = stack
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "ok", "redis": "ok"}


def test_health_reports_database_outage_without_leaking_details(stack):
    client, engine, _ = stack
    engine.connect.side_effect = OperationalError("SELECT 1", {}, Exception("secret-host"))
    response = client.get("/health")
    assert response.status_code == 503
    assert response.json() == {"status": "unavailable", "database": "unavailable", "redis": "ok"}
    assert "secret-host" not in response.text


def test_health_reports_redis_outage(stack):
    client, _, redis = stack
    redis.ping.side_effect = RedisConnectionError("secret-host")
    response = client.get("/health")
    assert response.status_code == 503
    assert response.json() == {"status": "unavailable", "database": "ok", "redis": "unavailable"}


def test_api_docs_are_off_in_production(stack):
    client, _, _ = stack
    assert client.get("/docs").status_code == 404
    assert client.get("/openapi.json").status_code == 404
