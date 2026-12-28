from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL

# Created by migration 0003, which also limits what it may do.
APP_DB_USER = "fraud_app"
# Created by migration 0004 for the AI investigator.
AGENT_READ_USER = "fraud_agent_read"
AGENT_WRITE_USER = "fraud_agent_write"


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

    # For bank systems, which send events and transfers. Staff log in instead.
    service_api_key: SecretStr = Field(min_length=32)

    # The only website whose pages may use the staff endpoints.
    dashboard_origin: str = Field(
        default="http://127.0.0.1:5173", pattern=r"^https?://[A-Za-z0-9.-]+(:[0-9]+)?$"
    )

    # Lets clients set the time of an event, for replaying simulated traffic only.
    replay_mode: bool = False

    # False lets the rules decide alone, for example to compare or if the model misbehaves.
    ml_enabled: bool = True

    @model_validator(mode="after")
    def check_safety(self) -> "Settings":
        if self.replay_mode and self.app_env == "production":
            raise ValueError("REPLAY_MODE is not allowed in production")
        return self

    @property
    def database_url(self) -> URL:
        return self.url_for(APP_DB_USER, self.app_db_password)


class AgentSettings(DatabaseSettings):
    """What the AI investigator needs. The API never receives these, and the other way round."""

    # The tools use a user that can only read. Reports are saved by another one that can
    # write reports and nothing else.
    agent_read_db_password: SecretStr
    agent_write_db_password: SecretStr

    # "claude" needs a key, costs money and sends masked data to Anthropic.
    # "ollama" is free and runs on this computer, but writes weaker reports.
    llm_provider: Literal["claude", "ollama"] = "claude"
    anthropic_api_key: SecretStr = SecretStr("")
    ollama_url: str = Field(default="http://127.0.0.1:11434", pattern=r"^https?://")
    # Without a model, the investigator refuses to start and alerts simply wait for a person.
    llm_model: str = Field(default="", max_length=64)
    # Each investigation costs money, and one attack can raise a hundred alerts.
    agent_daily_limit: int = Field(default=50, ge=1)

    @property
    def read_url(self) -> URL:
        return self.url_for(AGENT_READ_USER, self.agent_read_db_password)

    @property
    def write_url(self) -> URL:
        return self.url_for(AGENT_WRITE_USER, self.agent_write_db_password)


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
