from datetime import UTC, datetime, timedelta
from itertools import count

import pytest

from app.features.transfer import History, Velocity, build_features
from app.models import Account, Beneficiary, Device, Event, Transfer, User

pytestmark = pytest.mark.integration

NOW = datetime(2026, 1, 15, 12, tzinfo=UTC)
MOMENT = timedelta(microseconds=1)
MINUTE = timedelta(minutes=1)
numbers = count()


class Case:
    """One corporate account with a maker, a checker and a transfer waiting for a decision."""

    def __init__(self, db):
        self.db = db
        self.account = self.add(Account(type="corporate", typical_daily_amount_paise=100))
        self.maker = self.add(User(account_id=self.account.id, role="maker"))
        self.checker = self.add(User(account_id=self.account.id, role="checker"))
        self.maker_device = self.device(self.maker)
        self.checker_device = self.device(self.checker)
        payee = self.add(
            Beneficiary(
                account_id=self.account.id,
                bank_code="BANK01",
                account_ref="1",
                added_at=NOW - timedelta(hours=3),
            )
        )
        self.transfer = self.add(
            Transfer(
                idempotency_key=f"key-{next(numbers)}",
                account_id=self.account.id,
                beneficiary_id=payee.id,
                amount_paise=5,
                maker_id=self.maker.id,
                checker_id=self.checker.id,
                created_at=NOW,
            )
        )

    def add(self, row):
        self.db.add(row)
        self.db.flush()
        return row

    def device(self, user, age=timedelta(days=30), fingerprint=None):
        fingerprint = fingerprint or f"fp-{next(numbers)}"
        return self.add(Device(user_id=user.id, fingerprint=fingerprint, first_seen_at=NOW - age))

    def event(self, type_, user, device, ago=MINUTE, **changes):
        values = {
            "type": type_,
            "account_id": self.account.id,
            "user_id": user.id,
            "device_id": device.id,
            "transfer_id": self.transfer.id,
            "occurred_at": NOW - ago,
        }
        return self.add(Event(**{**values, **changes}))

    def features(self):
        return build_features(self.db, self.transfer, NOW, Velocity(1, 0))


@pytest.fixture
def case(db):
    return Case(db)


def test_nothing_recorded_means_nothing_verified(case):
    features = case.features()
    assert features.otp_event_id is features.approval_event_id is features.device_age is None
    assert features.beneficiary_age == timedelta(hours=3)


def test_complete_transfer(case):
    case.event("TRANSFER_CREATED", case.maker, case.maker_device)
    otp = case.event("OTP_VERIFIED", case.maker, case.maker_device)
    approval = case.event("TRANSFER_APPROVED", case.checker, case.checker_device)
    features = case.features()
    assert (features.otp_event_id, features.approval_event_id) == (otp.id, approval.id)
    assert features.device_age == timedelta(days=30)
    assert not features.same_user and not features.shared_device_ids


@pytest.mark.parametrize(
    ("ago", "valid"),
    [(10 * MINUTE, True), (10 * MINUTE + MOMENT, False), (-MOMENT, False)],
)
def test_otp_expires_after_ten_minutes_and_cannot_come_from_the_future(case, ago, valid):
    case.event("OTP_VERIFIED", case.maker, case.maker_device, ago=ago)
    assert (case.features().otp_event_id is not None) == valid


def test_otp_for_another_transfer_or_by_another_user_does_not_count(case):
    case.event("OTP_VERIFIED", case.maker, case.maker_device, transfer_id="tr_other")
    case.event("OTP_VERIFIED", case.checker, case.checker_device)
    assert case.features().otp_event_id is None


def test_approval_needs_the_checker_role(case):
    second_maker = case.add(User(account_id=case.account.id, role="maker"))
    case.transfer.checker_id = second_maker.id
    case.event("TRANSFER_APPROVED", second_maker, case.device(second_maker))
    assert case.features().approval_event_id is None


def test_same_fingerprint_is_the_same_device(case):
    twin = case.device(case.checker, fingerprint=case.maker_device.fingerprint)
    case.event("TRANSFER_CREATED", case.maker, case.maker_device)
    case.event("TRANSFER_APPROVED", case.checker, twin)
    assert case.features().shared_device_ids == (twin.id,)


def test_newest_device_used_by_the_maker_counts(case):
    new_device = case.device(case.maker, age=timedelta(hours=1))
    case.event("TRANSFER_CREATED", case.maker, case.maker_device)
    case.event("OTP_VERIFIED", case.maker, new_device)
    features = case.features()
    assert (features.device_id, features.device_age) == (new_device.id, timedelta(hours=1))


def test_failed_attempts_count_for_thirty_minutes_across_the_account(case):
    inside = [
        case.event("LOGIN_FAILED", case.maker, case.maker_device, ago=30 * MINUTE - MOMENT),
        case.event("OTP_FAILED", case.checker, case.checker_device, ago=timedelta(0)),
        case.event("LOGIN_FAILED", case.maker, case.maker_device, device_id=None),
    ]
    case.event("LOGIN_FAILED", case.maker, case.maker_device, ago=30 * MINUTE)
    case.event("LOGIN_FAILED", case.maker, case.maker_device, ago=-MOMENT)
    case.event("LOGIN_OK", case.maker, case.maker_device)
    assert set(case.features().failed_auth_event_ids) == {event.id for event in inside}


def test_newest_device_used_to_approve(case):
    new_device = case.device(case.checker, age=timedelta(hours=2))
    assert case.features().checker_device_age is None
    case.event("TRANSFER_APPROVED", case.checker, case.checker_device)
    case.event("TRANSFER_APPROVED", case.checker, new_device)
    assert case.features().checker_device_age == timedelta(hours=2)


def test_history_covers_24_hours_of_this_account_and_never_the_future(case):
    assert case.features().history == History(1, 5, 1, 1)
    established = case.add(
        Beneficiary(
            account_id=case.account.id,
            bank_code="BANK01",
            account_ref="2",
            added_at=NOW - timedelta(days=60),
        )
    )

    def earlier(ago, **changes):
        values = {
            name: getattr(case.transfer, name)
            for name in ("account_id", "beneficiary_id", "maker_id", "checker_id")
        }
        case.add(
            Transfer(
                **{**values, **changes},
                idempotency_key=f"key-{next(numbers)}",
                amount_paise=100,
                created_at=NOW - ago,
            )
        )

    earlier(MINUTE)
    earlier(timedelta(hours=24) - MOMENT, beneficiary_id=established.id)
    earlier(timedelta(hours=24))
    earlier(-MOMENT)
    other = Case(case.db)
    assert other.features().history == History(1, 5, 1, 1)
    assert case.features().history == History(3, 205, 2, 2)
