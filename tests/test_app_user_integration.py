"""The API's database user must not be able to rewrite history or raise its own access."""

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, ProgrammingError

pytestmark = pytest.mark.integration

FORBIDDEN = [
    "DELETE FROM audit_log",
    "UPDATE audit_log SET actor = 'x'",
    "TRUNCATE audit_log",
    "ALTER TABLE audit_log DISABLE TRIGGER ALL",
    "DROP TRIGGER audit_log_append_only ON audit_log",
    "DELETE FROM transfers",
    "UPDATE transfers SET amount_paise = 1",
    "UPDATE decisions SET action = 'ALLOW'",
    "DELETE FROM events",
    "UPDATE devices SET first_seen_at = now()",
    "UPDATE beneficiaries SET added_at = now()",
    "UPDATE accounts SET typical_daily_amount_paise = 1",
    "INSERT INTO users (id, account_id, role) VALUES ('u', 'a', 'checker')",
    "CREATE TABLE mine (id int)",
    "ALTER ROLE fraud_app SUPERUSER",
    "SET ROLE pg_read_server_files",
]


@pytest.mark.parametrize("statement", FORBIDDEN)
def test_forbidden(app_db, statement):
    with pytest.raises(DBAPIError, match=r"permission denied|must be owner") as error:
        app_db.execute(text(statement))
    assert isinstance(error.value, ProgrammingError)


def test_can_read_and_add_audit_entries(app_db):
    app_db.execute(
        text(
            "INSERT INTO audit_log (id, actor, action, target, details)"
            " VALUES ('aud_1', 'system', 'TEST', 't', '{}')"
        )
    )
    assert app_db.scalar(text("SELECT count(*) FROM audit_log")) == 1


def test_is_an_ordinary_user(app_db):
    row = app_db.execute(
        text(
            "SELECT rolsuper, rolcreaterole, rolcreatedb, rolbypassrls, rolreplication"
            " FROM pg_roles WHERE rolname = current_user"
        )
    ).one()
    assert not any(row)
