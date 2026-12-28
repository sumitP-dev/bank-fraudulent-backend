"""Even a hijacked AI investigator cannot change a decision, because Postgres refuses."""

import pytest
from sqlalchemy import text
from sqlalchemy.exc import ProgrammingError

pytestmark = pytest.mark.integration

FORBIDDEN_FOR_BOTH = [
    "UPDATE alerts SET status = 'RELEASED'",
    "UPDATE transfers SET status = 'RELEASED'",
    "UPDATE decisions SET action = 'ALLOW'",
    "INSERT INTO audit_log (id, actor, action, target, details) VALUES ('a','x','x','x','{}')",
    "SELECT * FROM audit_log",
    "SELECT * FROM staff",
    "SELECT * FROM staff_sessions",
    "DELETE FROM alerts",
    "DELETE FROM investigations",
    "TRUNCATE investigations",
    "SELECT account_ref FROM beneficiaries",
    "SELECT metadata FROM events",
    "SELECT idempotency_key FROM transfers",
    "CREATE TABLE mine (id int)",
    "SET ROLE fraud_app",
]


@pytest.mark.parametrize("statement", FORBIDDEN_FOR_BOTH)
def test_forbidden_for_both_users(agent_db, statement):
    with pytest.raises(ProgrammingError, match="permission denied"):
        agent_db.execute(text(statement))


@pytest.mark.parametrize("agent_db", ["read"], indirect=True)
@pytest.mark.parametrize(
    "statement",
    [
        "INSERT INTO investigations (id, alert_id) VALUES ('i', 'a')",
        "UPDATE investigations SET summary = 'x'",
    ],
)
def test_the_tools_user_cannot_write_at_all(agent_db, statement):
    with pytest.raises(ProgrammingError, match="permission denied"):
        agent_db.execute(text(statement))


@pytest.mark.parametrize("agent_db", ["read"], indirect=True)
def test_the_tools_user_has_no_write_privilege_anywhere(agent_db):
    rows = agent_db.execute(
        text(
            "SELECT table_name, privilege_type FROM information_schema.column_privileges"
            " WHERE grantee = current_user AND privilege_type <> 'SELECT'"
        )
    ).all()
    assert rows == []


@pytest.mark.parametrize("agent_db", ["write"], indirect=True)
@pytest.mark.parametrize("table", ["transfers", "accounts", "events", "decisions"])
def test_the_report_user_cannot_read_customer_data(agent_db, table):
    with pytest.raises(ProgrammingError, match="permission denied"):
        agent_db.execute(text(f"SELECT id FROM {table}"))  # noqa: S608


def test_the_api_cannot_forge_a_report(app_db):
    with pytest.raises(ProgrammingError, match="permission denied"):
        app_db.execute(text("UPDATE investigations SET summary = 'x'"))


def test_both_are_ordinary_users(agent_db):
    row = agent_db.execute(
        text(
            "SELECT rolsuper, rolcreaterole, rolcreatedb, rolbypassrls, rolreplication"
            " FROM pg_roles WHERE rolname = current_user"
        )
    ).one()
    assert not any(row)
