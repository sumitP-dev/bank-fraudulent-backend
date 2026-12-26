from datetime import UTC, datetime, timedelta, timezone

import pytest
from alembic import command
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import DBAPIError, IntegrityError, StatementError

from app.models import Account, AuditLog, Base, Beneficiary, Decision, Event, Transfer, User
from app.models.enums import AccountType, EventType, UserRole
from tests.conftest import alembic_config

pytestmark = pytest.mark.integration

NOW = datetime(2026, 1, 1, 12, tzinfo=UTC)


@pytest.fixture
def transfer(db):
    account = Account(type=AccountType.CORPORATE, typical_daily_amount_paise=10_000_00)
    db.add(account)
    db.flush()
    maker = User(account_id=account.id, role=UserRole.MAKER)
    payee = Beneficiary(account_id=account.id, bank_code="BANK01", account_ref="REF1", added_at=NOW)
    db.add_all([maker, payee])
    db.flush()
    transfer = Transfer(
        idempotency_key="key-1",
        account_id=account.id,
        beneficiary_id=payee.id,
        amount_paise=1,
        maker_id=maker.id,
        created_at=NOW,
    )
    db.add(transfer)
    db.flush()
    return transfer


def copy_of(transfer, **changes):
    fields = ("account_id", "beneficiary_id", "amount_paise", "maker_id")
    values = {name: getattr(transfer, name) for name in fields}
    return Transfer(**{**values, "idempotency_key": "key-2", **changes})


def test_migrations_match_models(database_url):
    command.check(alembic_config(database_url))


def test_migrations_can_be_undone_and_reapplied(database_url):
    config = alembic_config(database_url)
    engine = create_engine(database_url)
    try:
        command.downgrade(config, "base")
        assert inspect(engine).get_table_names() == ["alembic_version"]
    finally:
        command.upgrade(config, "head")
    assert set(Base.metadata.tables) <= set(inspect(engine).get_table_names())
    engine.dispose()


def test_large_paise_amount_is_stored_exactly(db, transfer):
    # Above 2**53, where a float would lose precision.
    db.add(copy_of(transfer, id="tr_big", amount_paise=2**53 + 1))
    db.flush()
    db.expire_all()
    assert db.get(Transfer, "tr_big").amount_paise == 2**53 + 1


@pytest.mark.parametrize("changes", [{"amount_paise": 0}, {"idempotency_key": "key-1"}])
def test_invalid_transfers_are_rejected(db, transfer, changes):
    db.add(copy_of(transfer, **changes))
    with pytest.raises(IntegrityError):
        db.flush()


def test_unknown_status_is_rejected_by_the_database(db, transfer):
    with pytest.raises(IntegrityError):
        db.execute(text("UPDATE transfers SET status = 'HACKED'"))


def test_a_transfer_has_only_one_decision(db, transfer):
    for _ in range(2):
        db.add(Decision(transfer_id=transfer.id, action="HOLD", rule_score=0, reasons=[]))
    with pytest.raises(IntegrityError):
        db.flush()


def test_times_are_returned_in_utc_and_naive_times_refused(db, transfer):
    ist = timezone(timedelta(hours=5, minutes=30))
    event = Event(
        type=EventType.LOGIN_OK,
        account_id=transfer.account_id,
        occurred_at=datetime(2026, 1, 1, 17, 30, tzinfo=ist),
    )
    db.add(event)
    db.flush()
    db.expire(event)
    assert event.occurred_at == NOW
    assert event.occurred_at.utcoffset() == timedelta(0)

    event.occurred_at = datetime(2026, 1, 1, 12)
    with pytest.raises(StatementError, match="timezone"):
        db.flush()


@pytest.mark.parametrize(
    "statement",
    ["UPDATE audit_log SET actor = 'x'", "DELETE FROM audit_log", "TRUNCATE audit_log"],
)
def test_audit_log_is_append_only(db, statement):
    db.add(AuditLog(actor="system", action="TEST", target="tr_1"))
    db.flush()
    with pytest.raises(DBAPIError, match="append-only"):
        db.execute(text(statement))
