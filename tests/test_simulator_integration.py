import json
from dataclasses import asdict

import pytest
from sqlalchemy import func, select

from app.models import Account, Beneficiary, Device, Event, Transfer, User

pytestmark = pytest.mark.integration


def copy_rows(db, model, rows):
    """Bulk load with COPY, which is one stream instead of thousands of INSERTs."""
    columns = ", ".join(rows[0])
    with db.connection().connection.cursor() as cursor:
        with cursor.copy(f"COPY {model.__tablename__} ({columns}) FROM STDIN") as copy:
            for row in rows:
                copy.write_row([json.dumps(v) if isinstance(v, dict) else v for v in row.values()])


def test_simulated_data_fits_the_database(db, world):
    tables = [
        (Account, world.accounts),
        (User, world.users),
        (Device, world.devices),
        (Beneficiary, world.beneficiaries),
        (Event, world.events),
        (Transfer, world.transfers),
    ]
    for model, records in tables:
        rows = [asdict(record) for record in records]
        if model is Transfer:
            rows = [{**row, "status": "PENDING"} for row in rows]
        copy_rows(db, model, rows)
        assert db.scalar(select(func.count()).select_from(model)) == len(rows)
