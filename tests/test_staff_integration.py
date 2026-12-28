"""Logging in, roles, and what the audit log says about people."""

import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest
from redis import Redis
from redis.backoff import NoBackoff
from redis.retry import Retry
from sqlalchemy import select, text, update
from sqlalchemy.exc import DBAPIError

from app.api.security import COOKIE
from app.clients import get_redis
from app.models import AuditLog, Staff, StaffSession
from app.staff import check_password, hash_password
from tests.api_helpers import DASHBOARD, PASSWORD, Company

pytestmark = pytest.mark.integration


@pytest.fixture
def person(api):
    """A new analyst: (id, username)."""
    name = f"p{uuid.uuid4().hex[:10]}"
    response = api.post("/v1/staff", staff(username=name), key="admin")
    assert response.status_code == 201, response.text
    return response.json()["id"], name


def staff(**changes):
    return {"username": "someone", "role": "analyst", "password": PASSWORD, **changes}


def try_login(api, username, password=PASSWORD, headers=DASHBOARD):
    body = {"username": username, "password": password}
    response = api.client.post("/v1/session", json=body, headers=headers)
    api.client.cookies.clear()
    return response


def me(api, headers):
    return api.client.get("/v1/session", headers=headers)


def actions(api, target):
    query = select(AuditLog.actor, AuditLog.action).where(AuditLog.target == target)
    return api.rows(query.order_by(AuditLog.created_at))


def test_passwords_are_salted_and_checked():
    first, second = hash_password(PASSWORD), hash_password(PASSWORD)
    assert first != second and PASSWORD not in first
    assert check_password(PASSWORD, first)
    assert not check_password(PASSWORD + " ", first)
    assert not check_password("", None)


def test_log_in_and_out(api, person):
    id_, name = person
    response = try_login(api, name.upper())
    assert response.json() == {"username": name, "role": "analyst"}
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie
    token = response.cookies[COOKIE]
    assert not api.rows(select(StaffSession.staff_id).where(StaffSession.token_hash == token))

    headers = {**DASHBOARD, "Cookie": f"{COOKIE}={token}"}
    assert me(api, headers).json()["username"] == name
    assert api.client.delete("/v1/session", headers=headers).status_code == 204
    assert me(api, headers).status_code == 401
    assert actions(api, id_) == [("admin", "STAFF_ADDED"), (name, "LOGIN")]


def test_in_production_the_cookie_needs_https(api, person, monkeypatch):
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "app_env", "production")
    assert "secure" in try_login(api, person[1]).headers["set-cookie"].lower()


def test_a_wrong_password_and_an_unknown_name_look_the_same(api, person):
    wrong, unknown = try_login(api, person[1], "wrong"), try_login(api, "my-typed-password")
    assert (wrong.status_code, wrong.json()) == (unknown.status_code, unknown.json())
    assert wrong.status_code == 401
    assert actions(api, person[0])[-1] == (person[1], "LOGIN_REFUSED")
    everything = api.rows(select(AuditLog.actor, AuditLog.target, AuditLog.details))
    assert "my-typed-password" not in str(everything)


def test_guessing_is_stopped_even_in_parallel(api, person):
    _, name = person
    with ThreadPoolExecutor(12) as pool:
        codes = list(pool.map(lambda _: try_login(api, name, "wrong").status_code, range(12)))
    assert sorted(codes) == [401] * 5 + [429] * 7
    assert try_login(api, name).status_code == 429  # not even the right one, for a while


def test_nobody_logs_in_while_guesses_cannot_be_counted(api, person):
    down = Redis(host="127.0.0.1", port=1, retry=Retry(NoBackoff(), 0))
    api.app.dependency_overrides[get_redis] = lambda: down
    try:
        assert try_login(api, person[1]).status_code == 503
    finally:
        del api.app.dependency_overrides[get_redis]


def test_a_session_ends_by_itself(api, person):
    headers = api.log_in(person[1])
    with api.owner.begin() as connection:
        connection.execute(
            update(StaffSession)
            .where(StaffSession.staff_id == person[0])
            .values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
        )
    assert me(api, headers).status_code == 401


def test_disabling_someone_works_at_once(api, person):
    id_, name = person
    headers = api.log_in(name)
    path = f"/v1/staff/{id_}"
    assert api.post(path, {"active": False}, key="admin").json()["active"] is False
    assert me(api, headers).status_code == 401
    assert try_login(api, name).status_code == 401
    api.post(path, {"active": True}, key="admin")
    assert me(api, headers).status_code == 401  # the old session stays dead
    assert try_login(api, name).status_code == 200


def test_changing_the_password_ends_other_sessions(api, person):
    _, name = person
    mine, stolen = api.log_in(name), api.log_in(name)
    new = "another long password"

    def change(current, new_password):
        body = {"current_password": current, "new_password": new_password}
        response = api.client.post("/v1/session/password", json=body, headers=mine)
        api.client.cookies.clear()
        return response

    assert change("wrong", new).status_code == 403
    assert change(PASSWORD, "short").status_code == 422
    changed = change(PASSWORD, new)
    assert changed.status_code == 204
    assert me(api, stolen).status_code == me(api, mine).status_code == 401
    fresh = {**DASHBOARD, "Cookie": f"{COOKIE}={changed.cookies[COOKIE]}"}
    assert me(api, fresh).status_code == 200
    assert try_login(api, name).status_code == 401
    assert try_login(api, name, new).status_code == 200


ADMIN_ONLY = [
    ("GET", "/v1/staff", None),
    ("POST", "/v1/staff", staff(username="friend", role="admin")),
    ("POST", "/v1/staff/stf_x", {"active": False}),
    ("GET", "/v1/audit", None),
]


@pytest.mark.parametrize(("method", "path", "body"), ADMIN_ONLY)
def test_an_analyst_is_refused_by_the_server(api, method, path, body):
    headers = api.headers("analyst")
    assert api.client.request(method, path, json=body, headers=headers).status_code == 403


def test_an_admin_can_work_on_alerts_too(api):
    assert api.get("/v1/alerts", key="admin").status_code == 200


@pytest.mark.parametrize("origin", [None, "null", "http://evil.example", "http://127.0.0.1:9999"])
def test_another_website_cannot_use_a_login(api, person, origin):
    headers = {"Cookie": api.headers("admin")["Cookie"]}
    if origin:
        headers["Origin"] = origin
    path = f"/v1/staff/{person[0]}"
    assert api.client.post(path, json={"active": False}, headers=headers).status_code == 403
    assert try_login(api, person[1], headers=headers).status_code == 403
    answer = api.client.get("/v1/alerts", headers=headers)
    assert "access-control-allow-origin" not in answer.headers  # the browser hides the answer


def test_the_dashboard_may_read_the_answers(api):
    answer = api.get("/v1/alerts")
    assert answer.headers["access-control-allow-origin"] == DASHBOARD["Origin"]
    assert answer.headers["access-control-allow-credentials"] == "true"


@pytest.mark.parametrize(
    "changes",
    [{"password": "elevenchars"}, {"role": "owner"}, {"username": "a b"}, {"active": True}],
)
def test_bad_accounts_are_refused(api, changes):
    assert api.post("/v1/staff", staff(**changes), key="admin").status_code == 422


def test_names_are_unique_and_admins_cannot_lock_themselves_out(api, person):
    taken = api.post("/v1/staff", staff(username=person[1].upper()), key="admin")
    assert taken.status_code == 409
    [(admin,)] = api.rows(select(Staff.id).where(Staff.username == "admin"))
    assert api.post(f"/v1/staff/{admin}", {"active": False}, key="admin").status_code == 409
    assert api.post("/v1/staff/stf_x", {"active": False}, key="admin").status_code == 404


def test_password_hashes_never_leave_the_server(api):
    assert "scrypt" not in api.get("/v1/staff", key="admin").text


def test_the_audit_log_names_each_person_and_step(api, person):
    _, name = person
    company = Company(api)
    body = company.request(authorise=False)
    company.evaluate(body)
    headers = api.log_in(name)
    [alert] = api.get("/v1/alerts", account_id=company.account).json()["items"]
    path = f"/v1/alerts/{alert['id']}"
    for _ in range(2):  # reloading is not a second view
        assert api.client.get(path, headers=headers).status_code == 200
    note = {"action": "BLOCK", "note": "Fraud"}
    assert api.client.post(f"{path}/resolve", json=note, headers=headers).status_code == 200
    assert actions(api, body["transfer_id"]) == [
        ("system", "TRANSFER_EVALUATED"),
        (name, "ALERT_VIEWED"),
        (name, "ALERT_BLOCKED"),
    ]
    listed = api.get("/v1/audit", key="admin", limit=2).json()
    assert [entry["action"] for entry in listed["items"]] == ["ALERT_BLOCKED", "ALERT_VIEWED"]
    assert listed["total"] > 2


def test_the_database_protects_names_and_roles(app_db):
    for statement in ("UPDATE staff SET role = 'admin'", "UPDATE staff SET username = 'x'"):
        with pytest.raises(DBAPIError, match="permission denied"):
            app_db.execute(text(statement))
        app_db.rollback()
