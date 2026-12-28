"""Let the restricted database users log in, with the passwords from .env."""

from psycopg import sql
from pydantic import SecretStr
from sqlalchemy import create_engine

from app.config import (
    AGENT_READ_USER,
    AGENT_WRITE_USER,
    APP_DB_USER,
    AgentSettings,
    OwnerSettings,
    get_settings,
)


def main() -> None:
    agent = AgentSettings()
    passwords: dict[str, SecretStr] = {
        APP_DB_USER: get_settings().app_db_password,
        AGENT_READ_USER: agent.agent_read_db_password,
        AGENT_WRITE_USER: agent.agent_write_db_password,
    }
    engine = create_engine(OwnerSettings().database_url)
    with engine.begin() as connection:
        driver = connection.connection.driver_connection
        for user, password in passwords.items():
            # Send only the hash, so the password cannot end up in the Postgres logs.
            hashed = driver.pgconn.encrypt_password(
                password.get_secret_value().encode(), user.encode(), b"scram-sha-256"
            ).decode()
            driver.execute(
                sql.SQL("ALTER ROLE {} LOGIN PASSWORD {}").format(
                    sql.Identifier(user), sql.Literal(hashed)
                )
            )
    print(f"{', '.join(passwords)} can log in")


if __name__ == "__main__":
    main()
