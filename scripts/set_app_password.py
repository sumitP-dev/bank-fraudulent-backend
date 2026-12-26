"""Let the restricted API user log in, with APP_DB_PASSWORD from .env."""

from psycopg import sql
from sqlalchemy import create_engine

from app.config import APP_DB_USER, OwnerSettings, get_settings


def main() -> None:
    password = get_settings().app_db_password.get_secret_value()
    engine = create_engine(OwnerSettings().database_url)
    with engine.begin() as connection:
        driver = connection.connection.driver_connection
        # Send only the hash, so the password cannot end up in the Postgres logs.
        hashed = driver.pgconn.encrypt_password(
            password.encode(), APP_DB_USER.encode(), b"scram-sha-256"
        ).decode()
        driver.execute(
            sql.SQL("ALTER ROLE {} LOGIN PASSWORD {}").format(
                sql.Identifier(APP_DB_USER), sql.Literal(hashed)
            )
        )
    print(f"{APP_DB_USER} can log in")


if __name__ == "__main__":
    main()
