import json
from dataclasses import asdict

import pytest
from sqlalchemy import create_engine, func, select, text

from app.models import Account, Beneficiary, Device, Event, Transfer, User
from tests.conftest import temporary_database

pytestmark = pytest.mark.integration


def insert_records(engine, tables):
    """Bulk load with COPY, which is one stream instead of thousands of INSERTs."""
    with engine.begin() as connection, connection.connection.cursor() as cursor:
        for model, records in tables:
            if not records:
                continue
            rows = [asdict(record) for record in records]
            columns = ", ".join(rows[0])
            with cursor.copy(f"COPY {model.__tablename__} ({columns}) FROM STDIN") as copy:
                for row in rows:
                    copy.write_row(
                        [json.dumps(v) if isinstance(v, dict) else v for v in row.values()]
                    )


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
