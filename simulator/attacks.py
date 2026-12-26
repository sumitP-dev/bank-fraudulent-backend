"""The four attack scenarios. They exist only inside this simulation.

Attack days are spread over the month, so a split by time has attacks on both sides.
"""

from datetime import datetime
from random import Random

from app.models.enums import EventType
from simulator.normal import REMARKS, usual_amount, whole_rupees
from simulator.world import (
    Beneficiary,
    Customer,
    Session,
    User,
    World,
    at_ist,
    make_ip,
    seconds,
)

ACCOUNT_TAKEOVER = "A_account_takeover"
MASS_DRAIN = "B_mass_drain"
AUTH_BYPASS = "C_auth_bypass"
SLOW_DRAIN = "D_slow_drain"

TAKEOVER_DAYS = [4, 9, 13, 18, 22, 27]
MASS_DRAIN_WAVES = [(9, 2), (22, 3)]  # (day, number of corporate accounts)
BYPASS_DAYS = [5, 8, 12, 15, 19, 21, 26, 28]
SLOW_DRAIN_DAYS = [7, 20]


def add_attacks(world: World) -> None:
    rng = world.stream("attacks")
    # Each victim is used once, so scenarios never overlap on one account.
    corporates = iter(rng.sample(world.corporates, len(world.corporates)))
    individuals = iter(rng.sample(world.individuals, len(world.individuals)))

    for index, day in enumerate(TAKEOVER_DAYS):
        victim = next(corporates if index % 2 == 0 else individuals)
        add_account_takeover(world, rng, victim, at_ist(day, rng.uniform(9, 22)))
    for day, count in MASS_DRAIN_WAVES:
        start = at_ist(day, rng.uniform(19, 22))
        for _ in range(count):
            add_mass_drain(world, rng, next(corporates), start + seconds(rng.randint(0, 300)))
    variants = ["no_otp", "no_approval", "same_user", "same_device"] * 2
    for day, variant in zip(BYPASS_DAYS, variants, strict=True):
        add_auth_bypass(world, rng, next(corporates), at_ist(day, rng.uniform(10, 18)), variant)
    for day in SLOW_DRAIN_DAYS:
        add_slow_drain(world, rng, next(corporates), at_ist(day, 21))


def add_account_takeover(world: World, rng: Random, victim: Customer, at: datetime) -> None:
    """A: stolen login, new device, new beneficiary, one or two large transfers."""
    maker, checker = take_over(world, rng, victim, at, failures=rng.choice([0, 2, 6]))
    for _ in range(rng.randint(1, 2)):
        at += seconds(rng.randint(400, 900))
        payee = world.add_payee_online(rng, maker, at - seconds(rng.randint(90, 300)))
        amount = whole_rupees(victim.account.typical_daily_amount_paise * rng.uniform(0.6, 2.0))
        steal(world, rng, maker, checker, payee, amount, at, ACCOUNT_TAKEOVER)


def add_mass_drain(world: World, rng: Random, victim: Customer, at: datetime) -> None:
    """B: a corporate account emptied through 100 to 150 quick transfers to many banks."""
    maker, checker = take_over(world, rng, victim, at)
    at += seconds(600)
    for _ in range(rng.randint(100, 150)):
        payee = world.add_payee_online(rng, maker, at - seconds(75))
        steal(world, rng, maker, checker, payee, usual_amount(rng, victim), at, MASS_DRAIN)
        at += seconds(rng.randint(2, 15))


def add_auth_bypass(
    world: World, rng: Random, victim: Customer, at: datetime, variant: str
) -> None:
    """C: one authorisation step is missing or fake. Everything else looks normal."""
    login_time = at - seconds(1200)
    maker = world.own_session(rng.choice(victim.makers), login_time)
    checker = world.own_session(victim.checker, login_time)
    if variant == "no_approval":
        checker = None
    elif variant == "same_user":
        checker = maker
    elif variant == "same_device":
        checker = register_device(
            world, rng, victim.checker, login_time, maker.ip, maker.device.fingerprint
        )
    world.login(rng, maker, at - seconds(900))
    for _ in range(rng.randint(1, 3)):
        payee = world.add_payee_online(rng, maker, at - seconds(120))
        amount = usual_amount(rng, victim)
        with_otp = variant != "no_otp"
        steal(world, rng, maker, checker, payee, amount, at, AUTH_BYPASS, with_otp=with_otp)
        at += seconds(rng.randint(180, 900))


def add_slow_drain(world: World, rng: Random, victim: Customer, at: datetime) -> None:
    """D: prepare one night, wait over 24 hours, then drain over two nights below every limit."""
    maker, checker = take_over(world, rng, victim, at)
    payees = []
    added_at = at + seconds(600)
    for _ in range(24):
        payees.append(world.add_payee_online(rng, maker, added_at))
        added_at += seconds(rng.randint(130, 170))  # at most 5 new payees in 10 minutes
    for night in (1, 2):
        paid_at = at + seconds((24 * night + 3) * 3600)
        world.login(rng, maker, paid_at - seconds(300))
        world.login(rng, checker, paid_at - seconds(240))
        for _ in range(60):
            amount = whole_rupees(
                victim.account.typical_daily_amount_paise * rng.uniform(0.02, 0.1)
            )
            steal(world, rng, maker, checker, rng.choice(payees), amount, paid_at, SLOW_DRAIN)
            paid_at += seconds(rng.randint(65, 90))  # at most 10 transfers in 10 minutes


def take_over(
    world: World, rng: Random, victim: Customer, at: datetime, failures: int = 0
) -> tuple[Session, Session | None]:
    """The attacker logs in as the maker and, on a corporate account, as the checker too.

    Two separate devices are used, so the simple shared-device check does not catch it.
    """
    maker = register_device(world, rng, rng.choice(victim.makers), at, make_ip(rng))
    world.login(rng, maker, at + seconds(20 * failures + 20), failures=failures)
    if victim.checker is None:
        return maker, None
    checker = register_device(world, rng, victim.checker, at + seconds(200), make_ip(rng))
    world.login(rng, checker, at + seconds(220))
    return maker, checker


def register_device(
    world: World,
    rng: Random,
    user: User,
    at: datetime,
    ip: str,
    fingerprint: str | None = None,
) -> Session:
    session = Session(user, world.add_device(rng, user, at, fingerprint), ip)
    world.record(rng, EventType.DEVICE_ADDED, session, at)
    return session


def steal(
    world: World,
    rng: Random,
    maker: Session,
    checker: Session | None,
    payee: Beneficiary,
    amount_paise: int,
    at: datetime,
    scenario: str,
    with_otp: bool = True,
) -> None:
    # Same wording as genuine payments, so remarks do not give the attack away.
    remarks = rng.choice(REMARKS)
    world.pay(
        rng, maker, checker, payee, amount_paise, at, remarks, scenario, True, with_otp=with_otp
    )
