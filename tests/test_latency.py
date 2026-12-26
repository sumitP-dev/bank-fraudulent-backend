"""Response time over real HTTP, on a database already holding a month of traffic."""

import time
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from statistics import median, quantiles

import httpx
import pytest
from sqlalchemy import create_engine, text

from app.models import Account, Beneficiary, Device, Event, Transfer, User
from ml.replay import insert_records
from ml.sandbox import running_api, temporary_database
from tests.api_helpers import NOW, Api, Company

pytestmark = pytest.mark.latency

REQUESTS = 1000
PARALLEL = 10


@pytest.fixture
def server(world):
    with temporary_database() as url:
        owner = create_engine(url)
        with owner.begin() as connection:
            connection.execute(text("ALTER TABLE transfers ALTER status SET DEFAULT 'ALLOWED'"))
        names = ("accounts", "users", "devices", "beneficiaries", "events", "transfers")
        models = (Account, User, Device, Beneficiary, Event, Transfer)
        insert_records(owner, [(m, getattr(world, n)) for m, n in zip(models, names, strict=True)])
        with owner.begin() as connection:
            connection.execute(text("ANALYZE"))
        with running_api(url) as base_url, httpx.Client(base_url=base_url, timeout=10) as client:
            yield Api(None, client, owner)
        owner.dispose()


def test_p95_is_under_200_ms(server):
    companies = [Company(server) for _ in range(20)]
    # Spread over time, so most transfers are allowed and take the usual path.
    moments = [NOW + timedelta(minutes=5 * (n // 20)) for n in range(REQUESTS)]
    with ThreadPoolExecutor(PARALLEL) as pool:
        numbers = range(REQUESTS)
        bodies = list(pool.map(lambda n: companies[n % 20].request(at=moments[n]), numbers))

        def timed(n):
            started = time.perf_counter()
            response = companies[n % 20].evaluate(bodies[n])
            return (time.perf_counter() - started) * 1000, response.json()["action"]

        results = list(pool.map(timed, numbers))
    times = [elapsed for elapsed, _ in results]
    p95 = quantiles(times, n=100)[94]
    print(
        f"\n{REQUESTS} requests, {PARALLEL} at a time:"
        f" median {median(times):.1f} ms, p95 {p95:.1f} ms, max {max(times):.1f} ms"
    )
    assert [action for _, action in results].count("ALLOW") == REQUESTS
    assert p95 < 200
