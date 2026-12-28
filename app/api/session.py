"""Log in, log out, and change one's own password."""

import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response, status
from redis import Redis
from redis.exceptions import RedisError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.security import (
    COOKIE,
    CurrentSettings,
    CurrentStaff,
    SessionToken,
    require_dashboard,
)
from app.clients import get_db, get_redis
from app.models import AuditLog, Staff
from app.schemas.staff import LoginRequest, Me, PasswordChange
from app.staff import (
    SESSION_LENGTH,
    check_password,
    end_all_sessions,
    end_session,
    hash_password,
    start_session,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/v1/session", dependencies=[Depends(require_dashboard)])
Database = Annotated[Session, Depends(get_db)]
Counters = Annotated[Redis, Depends(get_redis)]

MAX_TRIES = 5
TRIES_WINDOW_SECONDS = 15 * 60


@router.post("")
def log_in(
    body: LoginRequest,
    response: Response,
    db: Database,
    redis: Counters,
    settings: CurrentSettings,
) -> Me:
    tries = count_try(redis, settings.redis_key_prefix, body.username)
    staff = db.scalar(select(Staff).where(Staff.username == body.username))
    correct = check_password(
        body.password.get_secret_value(), staff.password_hash if staff else None
    )
    if not (staff and correct and staff.active):
        # A name that does not exist is not saved: people sometimes type their password there.
        db.add(
            AuditLog(
                actor=staff.username if staff else "unknown",
                action="LOGIN_REFUSED",
                target=staff.id if staff else "unknown",
            )
        )
        db.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Wrong username or password")
    forget_tries(redis, tries)
    set_cookie(response, start_session(db, staff), settings)
    db.add(AuditLog(actor=staff.username, action="LOGIN", target=staff.id))
    me = Me(username=staff.username, role=staff.role)
    db.commit()
    return me


@router.get("")
def who_am_i(staff: CurrentStaff) -> Me:
    return Me(username=staff.username, role=staff.role)


@router.delete("", status_code=status.HTTP_204_NO_CONTENT)
def log_out(response: Response, token: SessionToken, db: Database) -> None:
    # Works without a valid session too, so logging out never fails.
    if token:
        end_session(db, token)
        db.commit()
    response.delete_cookie(COOKIE)


@router.post("/password", status_code=status.HTTP_204_NO_CONTENT)
def change_password(
    body: PasswordChange,
    response: Response,
    staff: CurrentStaff,
    db: Database,
    redis: Counters,
    settings: CurrentSettings,
) -> None:
    tries = count_try(redis, settings.redis_key_prefix, staff.username)
    if not check_password(body.current_password.get_secret_value(), staff.password_hash):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "The current password is wrong")
    forget_tries(redis, tries)
    staff.password_hash = hash_password(body.new_password.get_secret_value())
    # Everyone who is logged in with the old password is logged out. This person continues.
    end_all_sessions(db, staff)
    set_cookie(response, start_session(db, staff), settings)
    db.add(AuditLog(actor=staff.username, action="PASSWORD_CHANGED", target=staff.id))
    db.commit()


def count_try(redis: Redis, prefix: str, username: str) -> str:
    """Counted before the password is checked, so parallel guesses cannot slip through."""
    key = f"{prefix}:login:{username}"
    try:
        with redis.pipeline() as pipeline:
            pipeline.incr(key)
            pipeline.expire(key, TRIES_WINDOW_SECONDS, nx=True)
            tries, _ = pipeline.execute()
    except RedisError as exc:
        logger.error("Login counter failed: %s", type(exc).__name__)
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Service unavailable") from exc
    if tries > MAX_TRIES:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS, "Too many attempts. Try again in 15 minutes."
        )
    return key


def forget_tries(redis: Redis, key: str) -> None:
    try:
        redis.delete(key)
    except RedisError as exc:
        logger.error("Login counter failed: %s", type(exc).__name__)


def set_cookie(response: Response, token: str, settings: CurrentSettings) -> None:
    response.set_cookie(
        COOKIE,
        token,
        max_age=int(SESSION_LENGTH.total_seconds()),
        httponly=True,  # JavaScript cannot read it
        samesite="strict",  # other websites cannot use it
        secure=settings.app_env == "production",  # local development has no HTTPS
    )
