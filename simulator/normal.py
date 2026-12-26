"""Genuine traffic, including the hard cases that look a little like fraud."""

from datetime import timedelta
from random import Random

from simulator.world import DAYS, RUPEE, START, Customer, Session, World, at_ist, seconds

REMARKS = ["Invoice payment", "Monthly payment", "Services", "Advance", "Settlement", "Rent", ""]
SALARY_DAYS = [0, 6, 29]  # 1st, 7th and 30th: all weekdays in this simulated month


def add_normal_traffic(world: World) -> None:
    # New phones and vendors come first, because later payments use them.
    rng = world.stream("normal")
    add_new_phones(world, rng)
    add_new_vendors(world, rng)
    add_forgotten_passwords(world, rng)
    for customer in world.corporates:
        add_salary_run(world, rng, customer)
        add_vendor_batches(world, rng, customer)
        for day in range(DAYS):
            if is_weekday(day):
                for _ in range(rng.randint(2, 8)):
                    pay_known_payee(world, rng, customer, day)
    for customer in world.individuals:
        for day in range(DAYS):
            if rng.random() < 0.4:
                pay_known_payee(world, rng, customer, day)


def pay_known_payee(world: World, rng: Random, customer: Customer, day: int) -> None:
    at = working_time(rng, customer, day)
    known = [p for p in customer.payees if p.added_at < at - timedelta(days=1)]
    maker, checker = sessions(world, rng, customer, at)
    world.login(rng, maker, at - seconds(rng.randint(90, 900)), failures=failed_logins(rng))
    world.pay(
        rng,
        maker,
        checker,
        rng.choice(known),
        usual_amount(rng, customer),
        at,
        rng.choice(REMARKS),
        "daily",
    )


def add_salary_run(world: World, rng: Random, customer: Customer) -> None:
    at = at_ist(rng.choice(SALARY_DAYS), rng.uniform(10, 16))
    maker, checker = sessions(world, rng, customer, at)
    world.login(rng, maker, at - seconds(600))
    for employee in customer.employees:
        salary = rng.randrange(20_000, 150_000, 500) * RUPEE
        world.pay(rng, maker, checker, employee, salary, at, "Salary", "salary_day")
        at += seconds(rng.randint(1, 8))


def add_vendor_batches(world: World, rng: Random, customer: Customer) -> None:
    """One batch a week, on the same weekday."""
    first_day = rng.choice([day for day in range(7) if is_weekday(day)])
    for day in range(first_day, DAYS, 7):
        at = at_ist(day, rng.uniform(11, 17))
        known = [p for p in customer.payees if p.added_at < at - timedelta(days=1)]
        maker, checker = sessions(world, rng, customer, at)
        world.login(rng, maker, at - seconds(600))
        for payee in rng.sample(known, rng.randint(5, len(known))):
            amount = usual_amount(rng, customer)
            world.pay(rng, maker, checker, payee, amount, at, "Invoice payment", "vendor_batch")
            at += seconds(rng.randint(5, 60))


def add_new_phones(world: World, rng: Random) -> None:
    """A new phone, then a payment to a known payee within a few hours."""
    for customer in rng.sample(world.corporates, 10) + rng.sample(world.individuals, 30):
        added_at = working_time(rng, customer, weekday(rng))
        user = rng.choice(customer.makers)
        session = world.replace_phone(rng, user, added_at)
        world.login(rng, session, added_at + seconds(30))
        at = added_at + seconds(rng.randint(600, 5 * 3600))
        _, checker = sessions(world, rng, customer, at)
        payee = rng.choice(customer.payees)
        amount = usual_amount(rng, customer)
        world.pay(rng, session, checker, payee, amount, at, rng.choice(REMARKS), "new_phone")


def add_new_vendors(world: World, rng: Random) -> None:
    """A genuine new payee, often paid a large first invoice. A few use a new phone as well."""
    chosen = rng.sample(world.corporates, 25) + rng.sample(world.individuals, 40)
    for index, customer in enumerate(chosen):
        added_at = working_time(rng, customer, weekday(rng))
        maker, _ = sessions(world, rng, customer, added_at)
        scenario = "new_vendor"
        if index % 10 == 0:
            maker = world.replace_phone(rng, maker.user, added_at - seconds(1200))
            scenario = "new_phone_and_vendor"
        world.login(rng, maker, added_at - seconds(120))
        payee = world.add_payee_online(rng, maker, added_at)
        customer.payees.append(payee)
        at = added_at + seconds(rng.randint(600, 5 * 3600))
        _, checker = sessions(world, rng, customer, at)
        share = rng.uniform(0.2, 1.2)
        amount = whole_rupees(customer.account.typical_daily_amount_paise * share)
        world.pay(rng, maker, checker, payee, amount, at, "New vendor", scenario)


def add_forgotten_passwords(world: World, rng: Random) -> None:
    """Five to seven failed logins by the real user, then a normal payment."""
    for customer in rng.sample(world.corporates, 5) + rng.sample(world.individuals, 15):
        at = working_time(rng, customer, weekday(rng))
        maker, checker = sessions(world, rng, customer, at)
        world.login(rng, maker, at - seconds(300), failures=rng.randint(5, 7))
        known = [p for p in customer.payees if p.added_at < at - timedelta(days=1)]
        amount = usual_amount(rng, customer)
        payee = rng.choice(known)
        world.pay(rng, maker, checker, payee, amount, at, rng.choice(REMARKS), "forgotten_password")


def sessions(world: World, rng: Random, customer: Customer, at) -> tuple[Session, Session | None]:
    # Use the device they had at login, up to 20 minutes before the payment.
    login_time = at - timedelta(minutes=20)
    maker = world.own_session(rng.choice(customer.makers), login_time)
    return maker, world.own_session(customer.checker, login_time) if customer.checker else None


def working_time(rng: Random, customer: Customer, day: int):
    return at_ist(day, rng.uniform(10, 18) if customer.is_corporate else rng.uniform(8, 18.5))


def usual_amount(rng: Random, customer: Customer) -> int:
    share = rng.uniform(0.02, 0.25) if customer.is_corporate else rng.uniform(0.05, 1.0)
    return whole_rupees(customer.account.typical_daily_amount_paise * share)


def whole_rupees(paise: float) -> int:
    return max(1, round(paise / RUPEE)) * RUPEE


def failed_logins(rng: Random) -> int:
    return rng.choices([0, 1, 2], weights=[90, 8, 2])[0]


def is_weekday(day: int) -> bool:
    return (START + timedelta(days=day)).weekday() < 5


def weekday(rng: Random) -> int:
    """Any weekday that leaves a day of history before it."""
    return rng.choice([day for day in range(1, DAYS) if is_weekday(day)])
