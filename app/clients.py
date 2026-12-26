"""Shared Postgres and Redis clients. Short timeouts so an outage fails fast."""

from collections.abc import Iterator
from functools import lru_cache
from typing import Annotated

from fastapi import Depends
from redis import Redis
from redis.backoff import NoBackoff
from redis.retry import Retry
from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session

from app.config import get_settings


@lru_cache
def get_engine() -> Engine:
    return create_engine(
        get_settings().database_url,
        pool_pre_ping=True,
        # Enough for every request thread, so a busy moment does not cause false holds.
        pool_size=20,
        max_overflow=20,
        pool_timeout=2,
        # Keep customer data out of error messages.
        hide_parameters=True,
        connect_args={
            "connect_timeout": 2,
            "options": "-c statement_timeout=3000 -c lock_timeout=2000",
        },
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


def get_db(engine: Annotated[Engine, Depends(get_engine)]) -> Iterator[Session]:
    with Session(engine) as session:
        yield session
