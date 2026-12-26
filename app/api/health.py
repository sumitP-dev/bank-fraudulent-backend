import logging
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Response, status
from pydantic import BaseModel
from redis import Redis
from redis.exceptions import RedisError
from sqlalchemy import Engine, text
from sqlalchemy.exc import SQLAlchemyError

from app.clients import get_engine, get_redis

logger = logging.getLogger(__name__)
router = APIRouter()

CheckResult = Literal["ok", "unavailable"]


class HealthResponse(BaseModel):
    status: CheckResult
    database: CheckResult
    redis: CheckResult


def check_database(engine: Engine) -> CheckResult:
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        return "ok"
    except SQLAlchemyError as exc:
        # Log the type only: driver messages can include connection details.
        logger.error("Database health check failed: %s", type(exc).__name__)
        return "unavailable"


def check_redis(client: Redis) -> CheckResult:
    try:
        client.ping()
        return "ok"
    except RedisError as exc:
        logger.error("Redis health check failed: %s", type(exc).__name__)
        return "unavailable"


@router.get("/health")
def health(
    response: Response,
    engine: Annotated[Engine, Depends(get_engine)],
    redis: Annotated[Redis, Depends(get_redis)],
) -> HealthResponse:
    database_result = check_database(engine)
    redis_result = check_redis(redis)
    healthy = database_result == "ok" and redis_result == "ok"
    if not healthy:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return HealthResponse(
        status="ok" if healthy else "unavailable",
        database=database_result,
        redis=redis_result,
    )
