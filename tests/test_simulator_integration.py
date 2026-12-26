import pytest
from sqlalchemy import create_engine, func, select, text

from app.models import Account, Beneficiary, Device, Event, Transfer, User
from ml.replay import insert_records
from ml.sandbox import temporary_database

pytestmark = pytest.mark.integration


def test_simulated_data_fits_the_database(world):
    with temporary_database() as url:
        engine = create_engine(url)
        with engine.begin() as connection:
            # Transfers get their status from the API, so the simulator does not provide one.
            connection.execute(text("ALTER TABLE transfers ALTER status SET DEFAULT 'PENDING'"))
        tables = [
            (Account, world.accounts),
            (User, world.users),
            (Device, world.devices),
            (Beneficiary, world.beneficiaries),
            (Event, world.events),
            (Transfer, world.transfers),
        ]
        insert_records(engine, tables)
        with engine.connect() as connection:
            for model, records in tables:
                count = connection.scalar(select(func.count()).select_from(model))
                assert count == len(records)
        engine.dispose()
