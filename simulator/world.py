"""The simulated bank: accounts, people, devices, payees, and everything they do."""

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from random import Random
from typing import Any

from app.models.enums import AccountType, EventType, UserRole

START = datetime(2026, 1, 1, tzinfo=UTC)
DAYS = 30
END = START + timedelta(days=DAYS)

CORPORATE_ACCOUNTS = 40
INDIVIDUAL_ACCOUNTS = 150
BANK_CODES = [f"BANK{number:02d}" for number in range(1, 41)]

RUPEE = 100  # paise


@dataclass
class Account:
    id: str
    type: AccountType
    typical_daily_amount_paise: int
    created_at: datetime


@dataclass
class User:
    id: str
    account_id: str
    role: UserRole


@dataclass
class Device:
    id: str
    user_id: str
    fingerprint: str
    first_seen_at: datetime


@dataclass
class Beneficiary:
    id: str
    account_id: str
    bank_code: str
    account_ref: str
    added_at: datetime


@dataclass
class Event:
    id: str
    type: EventType
    account_id: str
    user_id: str | None
    device_id: str | None
    ip: str
    transfer_id: str | None
    metadata: dict[str, Any]
    occurred_at: datetime


@dataclass
class Transfer:
    id: str
    idempotency_key: str
    account_id: str
    beneficiary_id: str
    amount_paise: int
    maker_id: str
    checker_id: str | None
    remarks: str
    created_at: datetime


@dataclass
class Label:
    """The truth about one transfer. Only the evaluation report may read it."""

    transfer_id: str
    is_fraud: bool
    scenario: str


@dataclass
class Customer:
    """An account with the people and payees that belong to it. Not written to disk."""

    account: Account
    makers: list[User]
    checker: User | None
    payees: list[Beneficiary]
    employees: list[Beneficiary] = field(default_factory=list)

    @property
    def is_corporate(self) -> bool:
        return self.account.type is AccountType.CORPORATE

    @property
    def users(self) -> list[User]:
        return [*self.makers, *([self.checker] if self.checker else [])]


@dataclass
class Session:
    """One person using one device from one IP address."""

    user: User
    device: Device
    ip: str


class World:
    def __init__(self, seed: int) -> None:
        self.seed = seed
        self.customers: list[Customer] = []
        self.accounts: list[Account] = []
        self.users: list[User] = []
        self.devices: list[Device] = []
        self.beneficiaries: list[Beneficiary] = []
        self.events: list[Event] = []
        self.transfers: list[Transfer] = []
        self.labels: list[Label] = []
        self._devices_by_user: dict[str, list[Device]] = {}
        self._home_ips: dict[str, str] = {}

        rng = self.stream("customers")
        for _ in range(CORPORATE_ACCOUNTS):
            self._add_corporate(rng)
        for _ in range(INDIVIDUAL_ACCOUNTS):
            self._add_individual(rng)

    def stream(self, name: str) -> Random:
        """A separate random stream per purpose, so changing one part leaves the rest alone."""
        return Random(f"{self.seed}:{name}")  # noqa: S311 (simulation, not security)

    @property
    def corporates(self) -> list[Customer]:
        return [customer for customer in self.customers if customer.is_corporate]

    @property
    def individuals(self) -> list[Customer]:
        return [customer for customer in self.customers if not customer.is_corporate]

    # People and things

    def add_device(
        self, rng: Random, user: User, at: datetime, fingerprint: str | None = None
    ) -> Device:
        device = Device(
            id=make_id(rng, "dev"),
            user_id=user.id,
            fingerprint=fingerprint or f"{rng.getrandbits(128):032x}",
            first_seen_at=at,
        )
        self.devices.append(device)
        return device

    def add_payee(self, rng: Random, account: Account, at: datetime) -> Beneficiary:
        payee = Beneficiary(
            id=make_id(rng, "ben"),
            account_id=account.id,
            bank_code=rng.choice(BANK_CODES),
            account_ref=f"{rng.randrange(10**11, 10**12)}",
            added_at=at,
        )
        self.beneficiaries.append(payee)
        return payee

    def own_session(self, user: User, at: datetime) -> Session:
        """The genuine user, on the newest device they own at that moment."""
        owned = [d for d in self._devices_by_user[user.id] if d.first_seen_at <= at]
        return Session(user, max(owned, key=lambda d: d.first_seen_at), self._home_ips[user.id])

    def replace_phone(self, rng: Random, user: User, at: datetime) -> Session:
        device = self.add_device(rng, user, at)
        self._devices_by_user[user.id].append(device)
        session = Session(user, device, self._home_ips[user.id])
        self.record_new_device(rng, session, at)
        return session

    def add_payee_online(self, rng: Random, session: Session, at: datetime) -> Beneficiary:
        account = next(a for a in self.accounts if a.id == session.user.account_id)
        payee = self.add_payee(rng, account, at)
        metadata = {
            "beneficiary_id": payee.id,
            "bank_code": payee.bank_code,
            "account_ref": payee.account_ref,
        }
        self.record(rng, EventType.BENEFICIARY_ADDED, session, at, metadata=metadata)
        return payee

    # Actions

    def record(
        self,
        rng: Random,
        type_: EventType,
        session: Session,
        at: datetime,
        transfer_id: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        self.events.append(
            Event(
                id=make_id(rng, "evt"),
                type=type_,
                account_id=session.user.account_id,
                user_id=session.user.id,
                device_id=session.device.id,
                ip=session.ip,
                transfer_id=transfer_id,
                metadata=metadata or {},
                occurred_at=at,
            )
        )

    def record_new_device(self, rng: Random, session: Session, at: datetime) -> None:
        metadata = {"fingerprint": session.device.fingerprint}
        self.record(rng, EventType.DEVICE_ADDED, session, at, metadata=metadata)

    def login(self, rng: Random, session: Session, at: datetime, failures: int = 0) -> None:
        """Log in at `at`, after some failed attempts in the minutes before."""
        for attempt in range(failures, 0, -1):
            self.record(rng, EventType.LOGIN_FAILED, session, at - seconds(20 * attempt))
        self.record(rng, EventType.LOGIN_OK, session, at)

    def pay(
        self,
        rng: Random,
        maker: Session,
        checker: Session | None,
        payee: Beneficiary,
        amount_paise: int,
        at: datetime,
        remarks: str,
        scenario: str,
        is_fraud: bool = False,
        with_otp: bool = True,
    ) -> Transfer:
        """Draft, verify and approve a transfer, then submit it for a decision at `at`.

        The draft starts 60 seconds earlier, so earlier steps need to leave that much room.
        """
        transfer = Transfer(
            id=make_id(rng, "tr"),
            idempotency_key=f"{rng.getrandbits(128):032x}",
            account_id=maker.user.account_id,
            beneficiary_id=payee.id,
            amount_paise=amount_paise,
            maker_id=maker.user.id,
            checker_id=checker.user.id if checker else None,
            remarks=remarks,
            created_at=at,
        )
        self.record(rng, EventType.TRANSFER_CREATED, maker, at - seconds(60), transfer.id)
        if with_otp:
            self.record(rng, EventType.OTP_SENT, maker, at - seconds(50), transfer.id)
            if rng.random() < 0.02:
                self.record(rng, EventType.OTP_FAILED, maker, at - seconds(40), transfer.id)
            self.record(rng, EventType.OTP_VERIFIED, maker, at - seconds(30), transfer.id)
        if checker:
            self.record(rng, EventType.TRANSFER_APPROVED, checker, at - seconds(10), transfer.id)
        self.transfers.append(transfer)
        self.labels.append(Label(transfer.id, is_fraud, scenario))
        return transfer

    # Setup

    def _add_corporate(self, rng: Random) -> None:
        account = self._add_account(
            rng, AccountType.CORPORATE, rng.randrange(500_000, 10_000_000, 50_000) * RUPEE
        )
        self.customers.append(
            Customer(
                account=account,
                makers=[self._add_user(rng, account, UserRole.MAKER) for _ in range(2)],
                checker=self._add_user(rng, account, UserRole.CHECKER),
                payees=self._add_old_payees(rng, account, rng.randint(10, 30)),
                employees=self._add_old_payees(rng, account, rng.randint(15, 60)),
            )
        )

    def _add_individual(self, rng: Random) -> None:
        account = self._add_account(
            rng, AccountType.INDIVIDUAL, rng.randrange(2_000, 30_000, 500) * RUPEE
        )
        self.customers.append(
            Customer(
                account=account,
                makers=[self._add_user(rng, account, UserRole.OWNER)],
                checker=None,
                payees=self._add_old_payees(rng, account, rng.randint(3, 10)),
            )
        )

    def _add_account(self, rng: Random, type_: AccountType, typical_paise: int) -> Account:
        created_at = START - timedelta(days=rng.randint(500, 2000))
        account = Account(make_id(rng, "acc"), type_, typical_paise, created_at)
        self.accounts.append(account)
        return account

    def _add_user(self, rng: Random, account: Account, role: UserRole) -> User:
        user = User(make_id(rng, "usr"), account.id, role)
        self.users.append(user)
        device = self.add_device(rng, user, START - timedelta(days=rng.randint(30, 400)))
        self._devices_by_user[user.id] = [device]
        self._home_ips[user.id] = make_ip(rng)
        return user

    def _add_old_payees(self, rng: Random, account: Account, count: int) -> list[Beneficiary]:
        return [
            self.add_payee(rng, account, START - timedelta(days=rng.randint(10, 400)))
            for _ in range(count)
        ]


def make_id(rng: Random, prefix: str) -> str:
    return f"{prefix}_{rng.getrandbits(128):032x}"


def make_ip(rng: Random) -> str:
    """Private range only, so no real host is named. Attackers use the same range."""
    return f"10.{rng.randrange(256)}.{rng.randrange(256)}.{rng.randrange(1, 255)}"


def seconds(count: float) -> timedelta:
    return timedelta(seconds=count)


def at_ist(day: int, hour: float) -> datetime:
    """A moment on the given day of the simulation, by the clock in India, in UTC."""
    return START + timedelta(days=day, hours=hour) - timedelta(hours=5, minutes=30)
