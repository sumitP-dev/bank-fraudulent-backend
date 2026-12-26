import pytest
from pydantic import ValidationError

from app.config import Settings


def test_passwords_are_hidden_when_settings_are_printed(test_env):
    printed = repr(Settings(_env_file=None))
    assert "test-pg-password" not in printed
    assert "test-redis-password" not in printed


@pytest.mark.parametrize("name", ["POSTGRES_PASSWORD", "REDIS_PASSWORD"])
def test_missing_password_stops_startup(test_env, name):
    test_env.delenv(name)
    with pytest.raises(ValidationError):
        Settings(_env_file=None)
