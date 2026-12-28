"""A private copy of the system for measuring and testing: throwaway database, own API process.

Nothing here touches the normal local database or its counters.
"""

import socket
import subprocess
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import httpx
from alembic import command
from alembic.config import Config
from sqlalchemy import URL, create_engine, text

from app.config import OwnerSettings

ROOT = Path(__file__).resolve().parent.parent


def alembic_config(url: URL) -> Config:
    config = Config(ROOT / "alembic.ini")
    config.attributes["url"] = url
    return config


@contextmanager
def temporary_database() -> Iterator[URL]:
    """A migrated database on the local Postgres, dropped afterwards."""
    # Always from here: POSTGRES_DB may itself be a temporary one that is gone at the end.
    admin_url = OwnerSettings().database_url.set(database="postgres")
    name = f"fraud_test_{uuid.uuid4().hex[:12]}"
    url = admin_url.set(database=name)
    # Check the connection first, in case Postgres restarted in the meantime.
    admin = create_engine(admin_url, isolation_level="AUTOCOMMIT", pool_pre_ping=True)
    with admin.connect() as connection:
        connection.execute(text(f"CREATE DATABASE {name}"))
    try:
        command.upgrade(alembic_config(url), "head")
        yield url
    finally:
        with admin.connect() as connection:
            connection.execute(text(f"DROP DATABASE {name} WITH (FORCE)"))
        admin.dispose()


@contextmanager
def running_api(database: URL, workers: int = 1, ml: bool = True) -> Iterator[str]:
    """The real API image over HTTP in replay mode. Yields its base URL.

    It runs inside Docker, beside Postgres and Redis. From outside, every query would cross
    Docker's port forwarding, which is slow and keeps the computer busy.
    """
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    settings = {
        "POSTGRES_DB": database.database,
        "APP_ENV": "development",
        "REPLAY_MODE": "true",
        "ML_ENABLED": str(ml).lower(),
        # The same seed has the same account ids, so each run needs its own counters.
        "REDIS_KEY_PREFIX": f"sandbox-{uuid.uuid4().hex}",
        "WEB_CONCURRENCY": str(workers),  # read by uvicorn
    }
    options = [option for name, value in settings.items() for option in ("-e", f"{name}={value}")]
    docker("compose", "build", "--quiet", "api")
    container = docker(
        *("compose", "run", "--detach", "--no-deps", "--publish", f"127.0.0.1:{port}:8000"),
        *options,
        "api",
    )
    url = f"http://127.0.0.1:{port}"
    try:
        wait_until_healthy(url)
        yield url
    finally:
        docker("rm", "--force", container)


def docker(*arguments: str) -> str:
    result = subprocess.run(  # noqa: S603
        ["docker", *arguments],  # noqa: S607
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip().splitlines()[-1] if result.stdout.strip() else ""


def wait_until_healthy(url: str, seconds: int = 20) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            if httpx.get(f"{url}/health", timeout=5).status_code == 200:
                return
        except httpx.TransportError:
            pass
        time.sleep(0.1)
    raise TimeoutError("the API did not start")
