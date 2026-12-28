import uuid
from collections import defaultdict

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.clients import get_engine, get_redis
from app.config import APP_DB_USER, AgentSettings, get_settings
from app.features.velocity import VelocityCounter, get_velocity_counter
from app.main import create_app
from ml.sandbox import temporary_database
from simulator.dataset import generate
from tests.api_helpers import DASHBOARD, Api

TEST_ENV = {
    "APP_ENV": "production",
    "APP_DB_PASSWORD": "test-pg-password",
    "POSTGRES_DB": "test",
    "POSTGRES_HOST": "postgres.invalid",
    "REDIS_HOST": "redis.invalid",
    "REDIS_PASSWORD": "test-redis-password",
    "SERVICE_API_KEY": "test-service-key-" + "s" * 32,
    "REPLAY_MODE": "false",
}


@pytest.fixture
def test_env(monkeypatch):
    """Fake settings, so unit tests never use the real .env or real services."""
    for key, value in TEST_ENV.items():
        monkeypatch.setenv(key, value)
    get_settings.cache_clear()
    yield monkeypatch
    get_settings.cache_clear()


@pytest.fixture(scope="session")
def database_url():
    with temporary_database() as url:
        yield url


@pytest.fixture(scope="module")
def api():
    """The real API as the restricted user, on its own database and its own Redis keys."""
    with temporary_database() as url, pytest.MonkeyPatch.context() as env:
        env.setenv("POSTGRES_DB", url.database)
        env.setenv("APP_ENV", "development")
        env.setenv("REPLAY_MODE", "true")
        env.setenv("DASHBOARD_ORIGIN", DASHBOARD["Origin"])
        env.setenv("REDIS_KEY_PREFIX", f"test-{uuid.uuid4().hex}")
        get_settings.cache_clear()
        get_engine.cache_clear()
        app = create_app()
        counter = VelocityCounter(get_redis(), prefix=f"test-{uuid.uuid4().hex}")
        app.dependency_overrides[get_velocity_counter] = lambda: counter
        owner = create_engine(url)
        with TestClient(app) as client:
            yield Api(app, client, owner)
        owner.dispose()
        get_engine().dispose()
    get_settings.cache_clear()
    get_engine.cache_clear()


@pytest.fixture
def db(database_url):
    """A session whose changes are rolled back after each test."""
    engine = create_engine(database_url)
    with Session(engine) as session:
        yield session
        session.rollback()
    engine.dispose()


@pytest.fixture
def app_db(database_url):
    """Like db, but as the restricted user the API logs in with."""
    password = get_settings().app_db_password.get_secret_value()
    engine = create_engine(database_url.set(username=APP_DB_USER, password=password))
    with Session(engine) as session:
        yield session
        session.rollback()
    engine.dispose()


@pytest.fixture(params=["read", "write"])
def agent_db(database_url, request):
    """As each of the two database users of the AI investigator."""
    settings = AgentSettings()
    url = settings.read_url if request.param == "read" else settings.write_url
    engine = create_engine(url.set(database=database_url.database))
    with Session(engine) as session:
        yield session
        session.rollback()
    engine.dispose()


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
