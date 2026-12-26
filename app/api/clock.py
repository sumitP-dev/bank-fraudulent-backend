from datetime import UTC, datetime

from fastapi import HTTPException, status

from app.config import Settings


def decision_time(requested: datetime | None, settings: Settings) -> datetime:
    """The server clock, except when replaying simulated traffic.

    A client that could choose the time could make a new device look old.
    """
    if requested is None:
        return datetime.now(UTC)
    if not settings.replay_mode:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "occurred_at is only accepted in replay mode"
        )
    return requested.astimezone(UTC)
