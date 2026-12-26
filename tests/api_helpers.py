import json
import uuid
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import Account, Beneficiary, Device, User
from simulator.dataset import encode

NOW = datetime(2026, 1, 15, 12, tzinfo=UTC)


@dataclass
class Api:
    app: FastAPI
    client: TestClient
    owner: Engine

    def post(self, path, body, key="service"):
        settings = get_settings()
        secret = settings.service_api_key if key == "service" else settings.analyst_api_key
        headers = {"X-API-Key": secret.get_secret_value()}
        return self.client.post(path, json=body, headers=headers)

    def get(self, path, key="analyst", **params):
        settings = get_settings()
        secret = settings.service_api_key if key == "service" else settings.analyst_api_key
        headers = {"X-API-Key": secret.get_secret_value()}
        return self.client.get(path, params=params, headers=headers)

    def rows(self, statement):
        with self.owner.connect() as connection:
            return connection.execute(statement).all()

    def add(self, *rows):
        """Reference data the API may not create itself, added as the database owner."""
        with Session(self.owner, expire_on_commit=False) as session:
            session.add_all(rows)
            session.commit()


class Company:
    """A corporate account with old devices and payees, ready to make clean transfers."""

    def __init__(self, api: Api, payees: int = 1, payee_age: timedelta = timedelta(days=30)):
        self.api = api
        name = uuid.uuid4().hex[:12]
        self.account, self.maker, self.checker = f"acc_{name}", f"mk_{name}", f"ck_{name}"
        self.maker_device, self.checker_device = f"dm_{name}", f"dc_{name}"
        self.payees = [f"ben_{name}_{n}" for n in range(payees)]
        old = NOW - timedelta(days=100)
        api.add(Account(id=self.account, type="corporate", typical_daily_amount_paise=1_000_000))
        api.add(
            User(id=self.maker, account_id=self.account, role="maker"),
            User(id=self.checker, account_id=self.account, role="checker"),
        )
        api.add(
            Device(id=self.maker_device, user_id=self.maker, fingerprint="1", first_seen_at=old),
            Device(
                id=self.checker_device, user_id=self.checker, fingerprint="2", first_seen_at=old
            ),
            *(
                Beneficiary(
                    id=payee,
                    account_id=self.account,
                    bank_code="BANK01",
                    account_ref=str(number),
                    added_at=NOW - payee_age,
                )
                for number, payee in enumerate(self.payees)
            ),
        )

    def event(self, type_, at=NOW, checker=False, **changes):
        body = {
            "type": type_,
            "account_id": self.account,
            "user_id": self.checker if checker else self.maker,
            "device_id": self.checker_device if checker else self.maker_device,
            "occurred_at": at.isoformat(),
            **changes,
        }
        return self.api.post("/v1/events", body)

    def request(self, at=NOW, payee=0, authorise=True, **changes):
        """A transfer request with its draft, OTP and approval already recorded."""
        transfer_id = f"tr_{uuid.uuid4().hex}"
        if authorise:
            before = at - timedelta(seconds=30)
            steps = [("TRANSFER_CREATED", False), ("OTP_VERIFIED", False)]
            for type_, checker in [*steps, ("TRANSFER_APPROVED", True)]:
                response = self.event(type_, before, checker, transfer_id=transfer_id)
                assert response.status_code == 201, response.text
        return {
            "transfer_id": transfer_id,
            "idempotency_key": uuid.uuid4().hex,
            "account_id": self.account,
            "beneficiary_id": self.payees[payee],
            "amount_paise": 10_000,
            "maker_id": self.maker,
            "checker_id": self.checker,
            "occurred_at": at.isoformat(),
            **changes,
        }

    def evaluate(self, body):
        return self.api.post("/v1/transfers/evaluate", body)


def event_body(event):
    return json.loads(json.dumps(asdict(event), default=encode))


def transfer_body(transfer):
    body = event_body(transfer)
    body["transfer_id"] = body.pop("id")
    body["occurred_at"] = body.pop("created_at")
    return body
