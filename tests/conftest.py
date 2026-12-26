import pytest

from app.config import get_settings

TEST_ENV = {
    "APP_ENV": "production",
    "POSTGRES_USER": "test",
    "POSTGRES_PASSWORD": "test-pg-password",
    "POSTGRES_DB": "test",
    "POSTGRES_HOST": "postgres.invalid",
    "REDIS_HOST": "redis.invalid",
    "REDIS_PASSWORD": "test-redis-password",
}


@pytest.fixture
def test_env(monkeypatch):
    """Fake settings, so unit tests never use the real .env or real services."""
    for key, value in TEST_ENV.items():
        monkeypatch.setenv(key, value)
    get_settings.cache_clear()
    yield monkeypatch
    get_settings.cache_clear()
