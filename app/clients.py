"""Shared Postgres and Redis clients. Short timeouts so an outage fails fast."""

from functools import lru_cache

from redis import Redis
from redis.backoff import NoBackoff
from redis.retry import Retry
from sqlalchemy import Engine, create_engine

from app.config import get_settings


@lru_cache
def get_engine() -> Engine:
    return create_engine(
        get_settings().database_url,
        pool_pre_ping=True,
        pool_timeout=2,
        connect_args={"connect_timeout": 2},
    )


@lru_cache
def get_redis() -> Redis:
    settings = get_settings()
    return Redis(
        host=settings.redis_host,
        port=settings.redis_port,
        password=settings.redis_password.get_secret_value(),
        socket_connect_timeout=1,
        socket_timeout=1,
        # The default client retries with backoff, which would delay a HOLD by seconds.
        retry=Retry(NoBackoff(), 0),
        decode_responses=True,
    )
