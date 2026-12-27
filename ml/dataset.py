"""Labelled feature rows for training, computed by the same code the API runs live.

Transfers are inserted one by one in time order, so no feature can see a later one.
"""

from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta

from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from app.features.transfer import TransferFeatures, build_features
from app.features.velocity import saved_velocity
from app.models import Account, Beneficiary, Device, Event, Transfer, User
from ml.replay import insert_records
from ml.sandbox import temporary_database
from simulator.dataset import generate
from simulator.world import END, START

# Training and tuning use only the days before this moment, testing only the days after it.
SPLIT = START + timedelta(days=16)
BEFORE, AFTER = (START, SPLIT), (SPLIT, END)

# Separate simulated banks, so the test also contains only accounts never seen in training.
TRAIN_SEEDS = tuple(range(101, 109))
TUNE_SEEDS = tuple(range(111, 115))
TEST_SEEDS = (42, 7, 201, 202, 203)

PROCESSES = 6


@dataclass(frozen=True)
class Row:
    seed: int
    transfer_id: str
    account_id: str
    created_at: datetime
    amount_paise: int
    is_fraud: bool
    scenario: str
    features: TransferFeatures


def build(jobs: list[tuple[int, tuple[datetime, datetime]]]) -> list[list[Row]]:
    """The rows of each (seed, period)."""
    with ProcessPoolExecutor(PROCESSES) as pool:
        return list(pool.map(build_one, *zip(*jobs, strict=True)))


def build_one(
    seed: int, period: tuple[datetime, datetime], accounts: set[str] | None = None
) -> list[Row]:
    start, end = period
    world = generate(seed)
    labels = {label.transfer_id: label for label in world.labels}
    earlier = [t for t in world.transfers if t.created_at < start]
    wanted: dict[str, list] = {}
    for transfer in world.transfers:  # already in time order
        chosen = accounts is None or transfer.account_id in accounts
        if chosen and start <= transfer.created_at < end:
            wanted.setdefault(transfer.account_id, []).append(transfer)

    rows = []
    with temporary_database() as url:
        engine = create_engine(url)
        with engine.begin() as connection:
            connection.execute(text("ALTER TABLE transfers ALTER status SET DEFAULT 'ALLOWED'"))
        insert_records(
            engine,
            [
                (Account, world.accounts),
                (User, world.users),
                (Device, world.devices),
                (Beneficiary, world.beneficiaries),
                (Event, world.events),
                (Transfer, earlier),
            ],
        )
        with engine.begin() as connection:
            connection.execute(text("ANALYZE"))
        for transfers in wanted.values():
            with Session(engine) as db:  # never committed
                for record in transfers:
                    label = labels[record.id]
                    rows.append(
                        Row(
                            seed=seed,
                            transfer_id=record.id,
                            account_id=record.account_id,
                            created_at=record.created_at,
                            amount_paise=record.amount_paise,
                            is_fraud=label.is_fraud,
                            scenario=label.scenario,
                            features=features_at_the_time(db, record),
                        )
                    )
        engine.dispose()
    return sorted(rows, key=lambda row: (row.created_at, row.transfer_id))


def features_at_the_time(db: Session, record) -> TransferFeatures:
    transfer = Transfer(**asdict(record))
    db.add(transfer)
    db.flush()
    now = record.created_at
    return build_features(db, transfer, now, saved_velocity(db, record.account_id, now))
