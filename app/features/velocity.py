"""How many transfers an account made in the last few minutes, except to established beneficiaries.

Redis counts atomically, so parallel requests each see a different total. Postgres is counted
as well and the higher number wins, so losing the Redis data cannot reset an account's limit.
"""

from datetime import datetime, timedelta
from typing import Annotated

from fastapi import Depends
from redis import Redis
from sqlalchemy import distinct, func, select
from sqlalchemy.orm import Session

from app.clients import get_redis
from app.config import Settings, get_settings
from app.features.transfer import Velocity
from app.models import Beneficiary, Transfer
from app.rules import thresholds as t

# Trim, add and count in one step. Nothing else can run in between.
# There is no upper time limit when counting: with parallel requests a slightly later
# transfer may be counted first, and ignoring it would let one extra transfer through.
RECORD = """
for _, key in ipairs(KEYS) do
    redis.call('ZREMRANGEBYSCORE', key, '-inf', ARGV[2])
end
if ARGV[3] ~= '' then
    redis.call('ZADD', KEYS[1], 'NX', ARGV[1], ARGV[3])
end
if ARGV[4] ~= '' then
    redis.call('ZADD', KEYS[2], 'GT', ARGV[1], ARGV[4])
end
for _, key in ipairs(KEYS) do
    redis.call('EXPIRE', key, ARGV[5])
end
return {redis.call('ZCARD', KEYS[1]), redis.call('ZCARD', KEYS[2])}
"""


class VelocityCounter:
    def __init__(self, redis: Redis, prefix: str) -> None:
        self._prefix = prefix
        self._record = redis.register_script(RECORD)

    def record(self, transfer: Transfer, now: datetime, beneficiary_age: timedelta) -> Velocity:
        """Count this transfer and return the totals. Counting it again changes nothing."""
        keys = [
            f"{self._prefix}:{{{transfer.account_id}}}:{name}"
            for name in ("transfers", "new_beneficiaries")
        ]
        transfers, new = self._record(
            keys=keys,
            args=[
                microseconds(now),
                microseconds(now - t.VELOCITY_WINDOW),
                transfer.id if beneficiary_age < t.ESTABLISHED_BENEFICIARY_AGE else "",
                transfer.beneficiary_id if beneficiary_age < t.NEW_BENEFICIARY_AGE else "",
                int(t.VELOCITY_WINDOW.total_seconds()) + 60,
            ],
        )
        return Velocity(transfers, new)


def saved_velocity(db: Session, account_id: str, now: datetime) -> Velocity:
    """The same counts from Postgres. It cannot see parallel requests that are not saved yet."""
    # The age when the transfer was made, as in Redis, not the age now.
    counts = Beneficiary.added_at > Transfer.created_at - t.ESTABLISHED_BENEFICIARY_AGE
    is_new = Beneficiary.added_at > Transfer.created_at - t.NEW_BENEFICIARY_AGE
    row = db.execute(
        select(
            func.count().filter(counts),
            func.count(distinct(Transfer.beneficiary_id)).filter(is_new),
        )
        .select_from(Transfer)
        .join(Beneficiary, Transfer.beneficiary_id == Beneficiary.id)
        .where(Transfer.account_id == account_id, Transfer.created_at > now - t.VELOCITY_WINDOW)
    ).one()
    return Velocity(*row)


def highest(first: Velocity, second: Velocity) -> Velocity:
    return Velocity(
        max(first.transfers, second.transfers),
        max(first.new_beneficiaries, second.new_beneficiaries),
    )


def microseconds(moment: datetime) -> int:
    return round(moment.timestamp() * 1_000_000)


def get_velocity_counter(
    redis: Annotated[Redis, Depends(get_redis)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> VelocityCounter:
    return VelocityCounter(redis, settings.redis_key_prefix)
