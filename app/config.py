from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL

# Created by migration 0003, which also limits what it may do.
APP_DB_USER = "fraud_app"


class DatabaseSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    postgres_db: str
    postgres_host: str
    postgres_port: int = 5432

    def url_for(self, username: str, password: SecretStr) -> URL:
        return URL.create(
            "postgresql+psycopg",
            username=username,
            password=password.get_secret_value(),
            host=self.postgres_host,
            port=self.postgres_port,
            database=self.postgres_db,
        )


class Settings(DatabaseSettings):
    """What the API needs. Secrets have no default on purpose, so a missing one stops startup."""

    app_env: Literal["development", "production"] = "production"

    app_db_password: SecretStr

    redis_host: str
    redis_port: int = 6379
    redis_password: SecretStr
    # Lets measurements run beside the normal counters without mixing with them.
    redis_key_prefix: str = "velocity"

    # Bank systems send events and transfers. Analysts read alerts and resolve them.
    service_api_key: SecretStr = Field(min_length=32)
    analyst_api_key: SecretStr = Field(min_length=32)

    # Lets clients set the time of an event, for replaying simulated traffic only.
    replay_mode: bool = False

    # False lets the rules decide alone, for example to compare or if the model misbehaves.
    ml_enabled: bool = True

    @model_validator(mode="after")
    def check_safety(self) -> "Settings":
        if self.replay_mode and self.app_env == "production":
            raise ValueError("REPLAY_MODE is not allowed in production")
        if self.service_api_key == self.analyst_api_key:
            raise ValueError("SERVICE_API_KEY and ANALYST_API_KEY must be different")
        return self

    @property
    def database_url(self) -> URL:
        return self.url_for(APP_DB_USER, self.app_db_password)


class OwnerSettings(DatabaseSettings):
    """The database owner, for migrations and tests only. The API never receives these."""

    postgres_user: str
    postgres_password: SecretStr

    @property
    def database_url(self) -> URL:
        return self.url_for(self.postgres_user, self.postgres_password)


@lru_cache
def get_settings() -> Settings:
    return Settings()
