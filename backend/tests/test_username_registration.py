import os
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from app.core.config import Settings
from app.main import create_app
from app.services.accounts import passwords

API = "/api/v1/auth"
PASSPHRASE = "synthetic-invitation-for-tests"
PASSWORD = "a-new-account-password"


@pytest.fixture
def invited():
    url = os.getenv("CAREERAGENT_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Requires a migrated disposable PostgreSQL database")
    settings = Settings(
        _env_file=None,
        app_env="test",
        database_url=url,
        registration_passphrase_hash=passwords.hash(PASSPHRASE),
    )
    with TestClient(create_app(settings), client=(uuid4().hex, 12345)) as client:
        yield client, url


def grant(client):
    response = client.post(API + "/registration-access", json={"passphrase": PASSPHRASE})
    assert response.status_code == 200, response.text
    assert "no-store" in response.headers["cache-control"]
    return response.json()["data"]["registration_token"]


def payload(token, username=None):
    return {
        "username": username or "user_" + uuid4().hex[:16],
        "password": PASSWORD,
        "registration_token": token,
    }


def test_invitation_required_and_no_email_registration_bypass(invited):
    client, _ = invited
    wrong = client.post(API + "/registration-access", json={"passphrase": "wrong-invite"})
    assert wrong.status_code == 403
    assert PASSPHRASE not in wrong.text
    assert client.post(API + "/register", json=payload("x" * 43)).status_code == 403
    assert client.post(API + "/register", json={"email": "old@example.com"}).status_code == 422
    rejected = client.post(
        API + "/registration-access",
        headers={"Origin": "https://evil.example"},
        json={"passphrase": PASSPHRASE},
    )
    assert rejected.status_code == 403


def test_username_registration_login_private_profile_and_single_use(invited):
    client, url = invited
    token = grant(client)
    body = payload(token)
    created = client.post(API + "/register", json=body)
    assert created.status_code == 201, created.text
    assert created.json()["data"]["status"] == "registered"
    assert client.get("/api/v1/me").status_code == 401
    assert client.post(API + "/register", json=payload(token)).status_code == 403
    login = client.post(
        API + "/login", json={"username": body["username"].upper(), "password": PASSWORD}
    )
    assert login.status_code == 200, login.text
    me = login.json()["data"]
    assert me["email"] is None and me["username"] == body["username"] and me["role"] == "user"
    assert client.get("/api/v1/me").json()["data"]["id"] == me["id"]
    headers = {"X-CSRF-Token": me["csrf_token"]}
    assert client.get("/api/v1/profile", headers=headers).status_code == 200
    exported = client.get("/api/v1/account/export", headers=headers)
    assert exported.status_code == 200
    assert exported.json()["data"]["records"]["users"][0]["username"] == body["username"]
    assert client.post(API + "/logout", headers=headers).status_code == 200
    assert client.get("/api/v1/me").status_code == 401
    assert (
        client.post(
            API + "/login", json={"username": body["username"], "password": "wrong"}
        ).status_code
        == 401
    )
    with create_engine(url).connect() as db:
        row = db.execute(
            text("SELECT password_hash, email_verified_at FROM users WHERE username=:u"),
            {"u": body["username"]},
        ).one()
        assert row[0].startswith("$argon2id$") and row[1] is None
        assert (
            db.execute(
                text("SELECT count(*) FROM registration_grants WHERE token_hash=:t"), {"t": token}
            ).scalar_one()
            == 0
        )


def test_duplicate_username_expiry_and_injected_role(invited):
    client, url = invited
    body = payload(grant(client))
    assert client.post(API + "/register", json=body).status_code == 201
    token = grant(client)
    duplicate = payload(token, body["username"].upper())
    assert client.post(API + "/register", json=duplicate).status_code == 409
    duplicate["username"] = "other_" + uuid4().hex[:16]
    assert client.post(API + "/register", json={**duplicate, "role": "admin"}).status_code == 422
    assert client.post(API + "/register", json=duplicate).status_code == 201
    token = grant(client)
    with create_engine(url).begin() as db:
        db.execute(
            text("UPDATE registration_grants SET expires_at=:at WHERE used_at IS NULL"),
            {"at": datetime.now(UTC) - timedelta(seconds=1)},
        )
    assert client.post(API + "/register", json=payload(token)).status_code == 403


def test_unconfigured_registration_fails_closed_and_wrong_codes_are_limited(invited):
    client, url = invited
    with TestClient(
        create_app(Settings(_env_file=None, app_env="test", database_url=url))
    ) as closed:
        response = closed.post(API + "/registration-access", json={"passphrase": PASSPHRASE})
        assert response.status_code == 503
    # A separate address exercises the persistent per-client guard without sharing other tests.
    with TestClient(client.app, client=(uuid4().hex, 12345)) as limited:
        for _ in range(8):
            assert (
                limited.post(
                    API + "/registration-access", json={"passphrase": "invalid"}
                ).status_code
                == 403
            )
        assert (
            limited.post(API + "/registration-access", json={"passphrase": PASSPHRASE}).status_code
            == 429
        )


@pytest.mark.parametrize("username", ["ab", "bad@name", "has space", "admin", "x" * 33])
def test_invalid_username_does_not_consume_grant(invited, username):
    client, _ = invited
    token = grant(client)
    assert client.post(API + "/register", json=payload(token, username)).status_code == 422
    assert client.post(API + "/register", json=payload(token)).status_code == 201


def test_trusted_proxy_clients_have_separate_invitation_limits(invited):
    app = ProxyHeadersMiddleware(invited[0].app, trusted_hosts="127.0.0.1")
    first = "2001:db8:" + uuid4().hex[:4] + ":1::1"
    second = "2001:db8:" + uuid4().hex[:4] + ":2::1"
    with TestClient(app, client=("127.0.0.1", 12345)) as proxy:
        for _ in range(8):
            assert (
                proxy.post(
                    API + "/registration-access",
                    headers={"X-Forwarded-For": first},
                    json={"passphrase": "wrong"},
                ).status_code
                == 403
            )
        assert (
            proxy.post(
                API + "/registration-access",
                headers={"X-Forwarded-For": first},
                json={"passphrase": PASSPHRASE},
            ).status_code
            == 429
        )
        assert (
            proxy.post(
                API + "/registration-access",
                headers={"X-Forwarded-For": second},
                json={"passphrase": PASSPHRASE},
            ).status_code
            == 200
        )


def test_untrusted_peer_cannot_spoof_forwarded_addresses_to_escape_limit(invited):
    app = ProxyHeadersMiddleware(invited[0].app, trusted_hosts="127.0.0.1")
    peer = "2001:db8:" + uuid4().hex[:4] + ":3::1"
    with TestClient(app, client=(peer, 12345)) as direct:
        for _ in range(8):
            assert (
                direct.post(
                    API + "/registration-access",
                    headers={"X-Forwarded-For": uuid4().hex},
                    json={"passphrase": "wrong"},
                ).status_code
                == 403
            )
        assert (
            direct.post(
                API + "/registration-access",
                headers={"X-Forwarded-For": uuid4().hex},
                json={"passphrase": PASSPHRASE},
            ).status_code
            == 429
        )
