from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from secrets import token_urlsafe
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import DBAPIError

from novapryx.db import Settings, api_engine, set_workspace, transaction
from novapryx.identity import PASSWORDS, digest
from novapryx.main import build_app
from novapryx.models import BrowserSession, Role, User

ORIGIN = "https://testserver"
API = "/api/v1"
COOKIE = "__Host-novapryx_session"
PASSWORD = "a disposable fixture password"


@pytest.fixture(scope="session")
def engine() -> Iterator[Engine]:
    engine = api_engine()
    with engine.connect() as connection:
        assert connection.scalar(text("SELECT current_user")) == "novapryx_api"
    yield engine
    engine.dispose()


@pytest.fixture
def client(engine: Engine) -> Iterator[TestClient]:
    with TestClient(
        build_app(engine, Settings(ORIGIN)), base_url=ORIGIN, client=(str(uuid4()), 50000)
    ) as client:
        yield client


def headers(token: str) -> dict[str, str]:
    return {"Origin": ORIGIN, "X-CSRF-Token": token}


def login_csrf(client: TestClient) -> dict[str, str]:
    return headers(client.get(f"{API}/auth/csrf").json()["csrf_token"])


def account(engine: Engine) -> tuple[UUID, str]:
    email = f"{uuid4()}@novapryx.example.org"
    with transaction(engine) as db:
        user = User(email=email, password_hash=PASSWORDS.hash(PASSWORD))
        db.add(user)
        db.flush()
        return user.id, email


def login(client: TestClient, email: str) -> dict[str, str]:
    response = client.post(
        f"{API}/auth/login", headers=login_csrf(client), json={"email": email, "password": PASSWORD}
    )
    assert response.status_code == 200, response.text
    return headers(response.json()["csrf_token"])


def workspace(client: TestClient, auth: dict[str, str]) -> str:
    response = client.post(f"{API}/workspaces", headers=auth, json={"name": str(uuid4())})
    assert response.status_code == 201, response.text
    assert response.json()["role"] == "Admin"
    return str(response.json()["id"])


def invite(client: TestClient, auth: dict[str, str], wid: str, email: str, role: Role) -> str:
    response = client.post(
        f"{API}/workspaces/{wid}/invitations", headers=auth, json={"email": email, "role": role}
    )
    assert response.status_code == 201, response.text
    return str(response.json()["token"])


def accept(client: TestClient, token: str, password: str = PASSWORD) -> dict[str, str]:
    response = client.post(
        f"{API}/auth/accept-invitation",
        headers=login_csrf(client),
        json={"token": token, "password": password},
    )
    assert response.status_code == 200, response.text
    return headers(response.json()["csrf_token"])


def test_sessions_are_revocable_and_rotated(client: TestClient, engine: Engine) -> None:
    uid, email = account(engine)
    assert client.get(f"{API}/auth/session").status_code == 401
    assert (
        client.post(f"{API}/auth/login", json={"email": email, "password": PASSWORD}).status_code
        == 403
    )
    response = client.post(
        f"{API}/auth/login", headers=login_csrf(client), json={"email": email, "password": PASSWORD}
    )
    assert response.status_code == 200, response.text
    cookie = response.headers["set-cookie"]
    assert "HttpOnly" in cookie and "Secure" in cookie and "SameSite=lax" in cookie
    assert "Domain=" not in cookie
    first_token = client.cookies[COOKIE]
    with transaction(engine) as db:
        stored = db.scalar(select(BrowserSession.digest).where(BrowserSession.user_id == uid))
        assert stored == digest(first_token)
        assert stored != first_token
    auth = login(client, email)
    second_token = client.cookies[COOKIE]
    assert first_token != second_token
    with TestClient(client.app, base_url=ORIGIN) as second:
        second.cookies.set(COOKIE, first_token)
        assert second.get(f"{API}/auth/session").status_code == 401
    assert client.post(f"{API}/auth/logout", headers=auth).status_code == 204
    client.cookies.set(COOKIE, second_token)
    assert client.get(f"{API}/auth/session").status_code == 401


def test_expired_sessions_and_csrf_are_rejected(client: TestClient, engine: Engine) -> None:
    uid, email = account(engine)
    expired_token = token_urlsafe(32)
    with transaction(engine) as db:
        db.add(
            BrowserSession(
                digest=digest(expired_token),
                user_id=uid,
                expires_at=datetime.now(UTC) - timedelta(seconds=1),
            )
        )
    client.cookies.set(COOKIE, expired_token, domain="testserver.local", path="/")
    assert client.get(f"{API}/auth/session").status_code == 401
    client.cookies.clear()
    auth = login(client, email)
    for wrong in ({}, {**auth, "Origin": "https://elsewhere.example.org"}, headers("incorrect")):
        response = client.post(f"{API}/workspaces", headers=wrong, json={"name": "Rejected"})
        assert response.status_code == 403
    assert client.get(f"{API}/workspaces").json() == []


def test_repeated_bad_credentials_are_throttled(client: TestClient, engine: Engine) -> None:
    _, email = account(engine)
    auth = login_csrf(client)
    for _ in range(10):
        response = client.post(
            f"{API}/auth/login",
            headers=auth,
            json={"email": email, "password": "incorrect password"},
        )
        assert response.status_code == 401
    response = client.post(
        f"{API}/auth/login", headers=auth, json={"email": email, "password": PASSWORD}
    )
    assert response.status_code == 429
    assert response.headers["retry-after"] == "300"


@pytest.mark.parametrize("role", [Role.MANAGER, Role.OPERATOR, Role.VIEWER])
def test_read_roles_cannot_mutate_team(client: TestClient, engine: Engine, role: Role) -> None:
    owner_id, owner_email = account(engine)
    _, guest_email = account(engine)
    owner_auth = login(client, owner_email)
    wid = workspace(client, owner_auth)
    token = invite(client, owner_auth, wid, guest_email, role)
    with TestClient(client.app, base_url=ORIGIN) as guest:
        auth = accept(guest, token)
        route = f"{API}/workspaces/{wid}"
        assert guest.get(f"{route}/members").status_code == 200
        assert guest.get(f"{API}/auth/session").json()["workspaces"][0]["role"] == role
        assert (
            guest.post(
                f"{route}/invitations", headers=auth, json={"email": owner_email, "role": "Admin"}
            ).status_code
            == 403
        )
        assert (
            guest.patch(
                f"{route}/members/{owner_id}", headers=auth, json={"role": "Viewer"}
            ).status_code
            == 403
        )
        assert guest.delete(f"{route}/members/{owner_id}", headers=auth).status_code == 403


def test_invite_is_single_use_and_new_member_can_sign_in(
    client: TestClient, engine: Engine
) -> None:
    _, email = account(engine)
    auth = login(client, email)
    wid = workspace(client, auth)
    new_email = f"{uuid4()}@novapryx.example.org"
    old_token = invite(client, auth, wid, new_email, Role.ADMIN)
    token = invite(client, auth, wid, new_email, Role.OPERATOR)
    with TestClient(client.app, base_url=ORIGIN) as invited:
        superseded = invited.post(
            f"{API}/auth/accept-invitation",
            headers=login_csrf(invited),
            json={"token": old_token, "password": PASSWORD},
        )
        assert superseded.status_code == 404
        new_auth = accept(invited, token)
        assert invited.get(f"{API}/auth/session").json()["email"] == new_email
        assert invited.post(f"{API}/auth/logout", headers=new_auth).status_code == 204
        assert (
            invited.post(
                f"{API}/auth/accept-invitation",
                headers=login_csrf(invited),
                json={"token": token, "password": PASSWORD},
            ).status_code
            == 404
        )
        login(invited, new_email)


def test_cross_workspace_api_and_role_revocation(client: TestClient, engine: Engine) -> None:
    _, primary_email = account(engine)
    secondary_id, secondary_email = account(engine)
    auth = login(client, primary_email)
    first = workspace(client, auth)
    with TestClient(client.app, base_url=ORIGIN) as other:
        other_auth = login(other, secondary_email)
        second = workspace(other, other_auth)
        assert other.get(f"{API}/workspaces/{first}/members").status_code == 404
        assert client.get(f"{API}/workspaces/{second}/members").status_code == 404
        assert (
            client.patch(
                f"{API}/workspaces/{second}/members/{secondary_id}",
                headers=auth,
                json={"role": "Manager"},
            ).status_code
            == 404
        )
        assert (
            client.post(
                f"{API}/workspaces/{second}/invitations",
                headers=auth,
                json={"role": "Admin", "email": secondary_email},
            ).status_code
            == 404
        )
        assert (
            client.delete(
                f"{API}/workspaces/{second}/members/{secondary_id}", headers=auth
            ).status_code
            == 404
        )
        assert [item["id"] for item in client.get(f"{API}/workspaces").json()] == [first]
        token = invite(client, auth, first, secondary_email, Role.MANAGER)
        accept(other, token)
        path = f"{API}/workspaces/{first}/members/{secondary_id}"
        assert client.patch(path, headers=auth, json={"role": "Viewer"}).status_code == 200
        assert other.get(f"{API}/auth/session").json()["workspaces"]
        assert client.delete(path, headers=auth).status_code == 204
        assert other.get(f"{API}/workspaces/{first}/members").status_code == 404


def test_concurrent_admin_removal_keeps_one_admin(client: TestClient, engine: Engine) -> None:
    first_id, first_email = account(engine)
    second_id, second_email = account(engine)
    first_auth = login(client, first_email)
    wid = workspace(client, first_auth)
    first_route = f"{API}/workspaces/{wid}/members/{first_id}"
    second_route = f"{API}/workspaces/{wid}/members/{second_id}"
    assert client.patch(first_route, headers=first_auth, json={"role": "Viewer"}).status_code == 409
    token = invite(client, first_auth, wid, second_email, Role.ADMIN)
    with TestClient(client.app, base_url=ORIGIN) as second:
        second_auth = accept(second, token)
        with ThreadPoolExecutor(max_workers=2) as pool:
            a = pool.submit(client.delete, first_route, headers=first_auth)
            b = pool.submit(second.delete, second_route, headers=second_auth)
            assert sorted([a.result().status_code, b.result().status_code]) == [204, 409]


def test_runtime_postgres_rls_blocks_cross_tenant_direct_sql(
    client: TestClient, engine: Engine
) -> None:
    _, email = account(engine)
    auth = login(client, email)
    first, second = workspace(client, auth), workspace(client, auth)
    with engine.connect() as connection:
        role = connection.execute(
            text("""
            SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user
        """)
        ).one()
        assert tuple(role) == (False, False)
        flags = connection.execute(
            text("""
            SELECT relrowsecurity, relforcerowsecurity, pg_get_userbyid(relowner) = current_user
            FROM pg_class WHERE oid IN ('workspaces'::regclass, 'memberships'::regclass,
                                        'invitations'::regclass)
        """)
        ).all()
        assert flags == [(True, True, False)] * 3
        assert connection.execute(text("SELECT id FROM workspaces")).all() == []
        with connection.begin_nested():
            connection.execute(
                text("SELECT set_config('novapryx.workspace_id', :id, true)"), {"id": first}
            )
            assert connection.scalars(text("SELECT id FROM workspaces")).all() == [UUID(first)]
            assert connection.execute(text("SELECT workspace_id FROM memberships")).all() == [
                (UUID(first),)
            ]
            assert (
                connection.scalar(
                    text("""
                WITH affected AS (
                    UPDATE workspaces SET name = 'Blocked' WHERE id = :id RETURNING id
                )
                SELECT count(*) FROM affected
            """),
                    {"id": second},
                )
                == 0
            )
        connection.commit()
        assert connection.execute(text("SELECT id FROM workspaces")).all() == []
        assert connection.execute(text("SELECT workspace_id FROM memberships")).all() == []
    with pytest.raises(DBAPIError) as error, transaction(engine) as db:
        set_workspace(db, UUID(first))
        db.execute(
            text("INSERT INTO workspaces (id, name) VALUES (:id, 'Blocked')"), {"id": uuid4()}
        )
    assert getattr(error.value.orig, "sqlstate", None) == "42501"
