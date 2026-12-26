"""API keys. Two roles, so the system that submits a transfer can never release it."""

from secrets import compare_digest
from typing import Annotated

from fastapi import Depends, HTTPException, Security, status
from fastapi.security import APIKeyHeader
from pydantic import SecretStr

from app.config import Settings, get_settings

header = APIKeyHeader(name="X-API-Key", auto_error=False)

ApiKey = Annotated[str | None, Security(header)]
CurrentSettings = Annotated[Settings, Depends(get_settings)]


def require_service(key: ApiKey, settings: CurrentSettings) -> None:
    check(key, settings.service_api_key)


def require_analyst(key: ApiKey, settings: CurrentSettings) -> None:
    check(key, settings.analyst_api_key)


def check(key: str | None, expected: SecretStr) -> None:
    # compare_digest takes the same time wherever the first difference is.
    if not compare_digest((key or "").encode(), expected.get_secret_value().encode()):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid API key")
