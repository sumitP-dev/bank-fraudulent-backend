from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from sqlalchemy import select

from app.models import AuditLog, Transfer
from tests.api_helpers import NOW, Company

pytestmark = pytest.mark.integration


def held_transfer(api):
    """A transfer held for a missing approval. Returns the company, request and alert."""
    company = Company(api)
    body = company.request(authorise=False, remarks="<script>alert(1)</script>")
    company.event("OTP_VERIFIED", NOW - timedelta(seconds=30), transfer_id=body["transfer_id"])
    assert company.evaluate(body).json()["action"] == "HOLD"
    [alert] = api.get("/v1/alerts", account_id=company.account).json()["items"]
    return company, body, alert


def resolve(api, alert_id, **body):
    return api.post(f"/v1/alerts/{alert_id}/resolve", body, key="analyst")


def test_list_filters_and_pages(api):
    company, body, alert = held_transfer(api)
    assert alert["transfer_id"] == body["transfer_id"]
    assert (alert["status"], alert["rules"]) == ("OPEN", ["R3_MISSING_AUTH"])

    second = company.request(authorise=False)
    company.evaluate(second)
    page = api.get("/v1/alerts", account_id=company.account, limit=1, offset=1).json()
    assert (page["total"], len(page["items"])) == (2, 1)
    assert api.get("/v1/alerts", account_id=company.account, action="STEP_UP").json()["total"] == 0
    assert api.get("/v1/alerts", account_id=company.account, status="BLOCKED").json()["total"] == 0
    assert api.get("/v1/alerts", limit=101).status_code == 422
    assert api.get("/v1/alerts", status="NOPE").status_code == 422


def test_detail_explains_the_decision(api):
    _, body, alert = held_transfer(api)
    detail = api.get(f"/v1/alerts/{alert['id']}").json()
    assert detail["reasons"][0]["detail"] == "No valid checker approval for this transfer"
    assert detail["transfer"]["remarks"] == body["remarks"]
    assert detail["transfer"]["status"] == "HELD"
    assert [event["type"] for event in detail["events"]] == ["OTP_VERIFIED"]
    assert detail["investigation"] is None
    assert [entry["action"] for entry in detail["history"]] == [
        "TRANSFER_EVALUATED",
        "ALERT_VIEWED",
    ]
    assert detail["severity"] == alert["severity"] == "HIGH"
    assert api.get("/v1/alerts/alt_unknown").status_code == 404


def test_detail_includes_the_failed_logins_behind_a_step_up(api):
    company = Company(api)
    for _ in range(5):
        company.event("LOGIN_FAILED", NOW - timedelta(minutes=5))
    company.evaluate(company.request())
    [alert] = api.get("/v1/alerts", account_id=company.account).json()["items"]
    detail = api.get(f"/v1/alerts/{alert['id']}").json()
    evidence = set(detail["reasons"][0]["evidence_ids"])
    failed = {event["id"] for event in detail["events"] if event["type"] == "LOGIN_FAILED"}
    assert len(evidence) == 5 and evidence == failed


@pytest.mark.parametrize(("action", "status"), [("RELEASE", "RELEASED"), ("BLOCK", "BLOCKED")])
def test_resolving_updates_the_transfer_and_the_audit_log(api, action, status):
    _, body, alert = held_transfer(api)
    response = resolve(api, alert["id"], action=action, note="  Called the customer  ")
    assert response.json() == {"id": alert["id"], "status": status, "transfer_status": status}
    transfer = body["transfer_id"]
    assert api.rows(select(Transfer.status).where(Transfer.id == transfer)) == [(status,)]
    entries = api.rows(
        select(AuditLog.actor, AuditLog.action, AuditLog.details)
        .where(AuditLog.target == transfer)
        .order_by(AuditLog.created_at)
    )
    details = {"alert_id": alert["id"], "note": "Called the customer"}
    assert entries[-1] == ("analyst", f"ALERT_{status}", details)
    assert api.get(f"/v1/alerts/{alert['id']}").json()["closed_at"]


@pytest.mark.parametrize(
    "body",
    [
        {"action": "BLOCK"},
        {"action": "BLOCK", "note": "   "},
        {"action": "ALLOW", "note": "x"},
        {"note": "x"},
    ],
)
def test_a_note_and_a_valid_action_are_required(api, body):
    _, _, alert = held_transfer(api)
    assert resolve(api, alert["id"], **body).status_code == 422
    assert api.get(f"/v1/alerts/{alert['id']}").json()["status"] == "OPEN"


def test_only_the_first_of_many_parallel_resolutions_counts(api):
    _, body, alert = held_transfer(api)
    actions = ["RELEASE", "BLOCK"] * 5
    with ThreadPoolExecutor(10) as pool:
        responses = list(
            pool.map(lambda action: resolve(api, alert["id"], action=action, note="x"), actions)
        )
    codes = sorted(response.status_code for response in responses)
    assert codes == [200] + [409] * 9
    entries = api.rows(select(AuditLog.id).where(AuditLog.target == body["transfer_id"]))
    assert len(entries) == 2
    assert resolve(api, "alt_unknown", action="BLOCK", note="x").status_code == 404


def test_a_retry_cannot_undo_a_block(api):
    company, body, alert = held_transfer(api)
    resolve(api, alert["id"], action="BLOCK", note="Fraud")
    assert company.evaluate(body).json()["action"] == "HOLD"
    transfer = select(Transfer.status).where(Transfer.id == body["transfer_id"])
    assert api.rows(transfer) == [("BLOCKED",)]


def test_metrics_count_what_happened(api):
    before = api.get("/v1/metrics").json()
    company, body, alert = held_transfer(api)
    company.evaluate(company.request())
    resolve(api, alert["id"], action="BLOCK", note="Fraud")
    after = api.get("/v1/metrics").json()

    def change(group, name):
        return after[group][name] - before[group].get(name, 0)

    assert (change("decisions", "ALLOW"), change("decisions", "HOLD")) == (1, 1)
    assert change("alerts", "BLOCKED") == 1
    assert change("rules_fired", "R3_MISSING_AUTH") == 1
    amount = after["blocked_amount_paise"] - before["blocked_amount_paise"]
    assert amount == body["amount_paise"]
    assert 0 < after["alert_precision"] <= 1
