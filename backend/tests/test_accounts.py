import os
from datetime import UTC, datetime, timedelta
from typing import Annotated
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import pytest
from fastapi import Depends
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.api.account_dependencies import require_admin
from app.core.config import Settings
from app.db.engine import create_database_engine
from app.domain.accounts import RESUME_CONSENT, RESUME_CONSENT_VERSION, Principal
from app.main import create_app
from app.services.accounts import digest, request_action

PASSWORD = "test-account-password"
BASE = "/api/v1"


@pytest.fixture
def accounts(monkeypatch):
    url = os.environ.get("CAREERAGENT_TEST_DATABASE_URL")
    if not url:
        pytest.skip(
            "Set CAREERAGENT_TEST_DATABASE_URL to a migrated disposable PostgreSQL database"
        )
    settings = Settings(_env_file=None, app_env="test", database_url=url, smtp_host="localhost")
    messages = []
    monkeypatch.setattr("app.integrations.mail.send_mail", lambda *args: messages.append(args))
    with TestClient(create_app(settings)) as client:
        yield client, messages, url


def signup(client, messages, email):
    """Seed a pending legacy identity; public email registration has been removed."""
    settings = client.app.state.settings
    engine = create_database_engine(settings.database_url.get_secret_value(), 2)
    try:
        with Session(engine) as db:
            delivery = request_action(db, settings, email, "email_verify")
            assert delivery is not None
            return delivery[2]
    finally:
        engine.dispose()


def verify(client, token):
    return client.post(f"{BASE}/auth/email/verify", json={"token": token, "password": PASSWORD})


def login(client, email, password=PASSWORD):
    return client.post(f"{BASE}/auth/login", json={"email": email, "password": password})


def address():
    return f"{uuid4().hex}@example.com"


def test_registration_cookie_csrf_and_logout(accounts):
    client, messages, url = accounts
    email = address()
    token = signup(client, messages, email)
    assert client.get(f"{BASE}/me").status_code == 401
    assert verify(client, token).status_code == 200
    assert verify(client, token).status_code == 400
    response = login(client, email.upper())
    assert response.status_code == 200
    assert "httponly" in response.headers["set-cookie"].lower()
    assert "samesite=lax" in response.headers["set-cookie"].lower()
    me = client.get(f"{BASE}/me").json()["data"]
    assert me["email"] == email
    assert me["role"] == "user"
    assert client.post(f"{BASE}/auth/logout").status_code == 403
    assert (
        client.post(f"{BASE}/auth/logout", headers={"X-CSRF-Token": me["csrf_token"]}).status_code
        == 200
    )
    assert client.get(f"{BASE}/profile").status_code == 401
    engine = create_database_engine(url, 2)
    try:
        with engine.connect() as connection:
            row = connection.execute(
                text("SELECT password_hash FROM users WHERE email = :email"), {"email": email}
            ).scalar_one()
            assert row.startswith("$argon2id$")
            assert (
                connection.execute(
                    text("SELECT COUNT(*) FROM auth_action_tokens WHERE token_hash = :token"),
                    {"token": token},
                ).scalar_one()
                == 0
            )
    finally:
        engine.dispose()


def test_password_reset_invalidates_existing_sessions_and_expired_tokens(accounts):
    client, messages, url = accounts
    email = address()
    assert verify(client, signup(client, messages, email)).status_code == 200
    assert login(client, email).status_code == 200
    response = client.post(f"{BASE}/auth/password-reset/request", json={"email": email})
    assert response.status_code == 202
    first = parse_qs(urlsplit(messages[-1][3]).fragment)["token"][0]
    engine = create_database_engine(url, 2)
    try:
        with engine.begin() as connection:
            connection.execute(
                text(
                    "UPDATE auth_action_tokens SET expires_at = :expiry WHERE purpose = "
                    "'password_reset' AND user_id = (SELECT id FROM users WHERE email = :email)"
                ),
                {"expiry": datetime.now(UTC) - timedelta(minutes=1), "email": email},
            )
    finally:
        engine.dispose()
    reset = f"{BASE}/auth/password-reset/confirm"
    assert (
        client.post(reset, json={"token": first, "password": "new-test-password"}).status_code
        == 400
    )
    assert (
        client.post(f"{BASE}/auth/password-reset/request", json={"email": email}).status_code == 202
    )
    second = parse_qs(urlsplit(messages[-1][3]).fragment)["token"][0]
    assert (
        client.post(reset, json={"token": second, "password": "new-test-password"}).status_code
        == 200
    )
    assert (
        client.post(reset, json={"token": second, "password": "another-password"}).status_code
        == 400
    )
    assert client.get(f"{BASE}/me").status_code == 401
    assert login(client, email).status_code == 401
    assert login(client, email, "new-test-password").status_code == 200


def test_profiles_are_isolated_and_consent_versions_are_saved(accounts):
    client, messages, url = accounts
    first, second = address(), address()
    for email in (first, second):
        assert verify(client, signup(client, messages, email)).status_code == 200
    with TestClient(client.app) as other:
        a = login(client, first).json()["data"]
        b = login(other, second).json()["data"]
        headers = {"X-CSRF-Token": a["csrf_token"]}
        profile = f"{BASE}/profile"
        assert client.get(profile, headers=headers).json()["data"]["profile_version"] == 1
        assert client.get(profile).status_code == 403
        assert other.get(profile, headers=headers).status_code == 403
        assert (
            client.patch(profile, json={"profile_version": 1, "school": "Private"}).status_code
            == 403
        )
        assert (
            client.patch(
                profile,
                headers={"X-CSRF-Token": b["csrf_token"]},
                json={"profile_version": 1, "school": "Private"},
            ).status_code
            == 403
        )
        assert (
            client.patch(
                profile,
                headers=headers,
                json={"profile_version": 1, "user_id": b["id"]},
            ).status_code
            == 422
        )
        payload = {
            "profile_version": 1,
            "school": "Private university",
            "education_level": "master",
            "major": "Computer science",
            "graduation_year": 2027,
            "preferred_locations": ["上海"],
            "target_categories": ["Backend"],
            "target_recruitment_type": "internship",
            "experiences": [
                {
                    "kind": "project",
                    "organization": "Project A",
                    "responsibility": "API design",
                    "start_month": "2025-04",
                    "end_month": "2025-07",
                    "contribution": "Implemented the service",
                },
                {"kind": "internship", "organization": "Company A"},
            ],
            "skills_in_matching": False,
            "allow_external_resume_processing": True,
        }
        response = client.patch(profile, headers=headers, json=payload)
        assert response.status_code == 200, response.json()
        assert response.json()["data"]["profile_version"] == 2
        assert client.patch(profile, headers=headers, json=payload).status_code == 409
        result = other.get(
            profile, headers={"X-CSRF-Token": b["csrf_token"]}, params={"user_id": a["id"]}
        ).json()["data"]
        assert result["school"] is None
        assert result["experiences"] == []
        assert result["allow_external_resume_processing"] is False
        refreshed = login(client, first)
        assert refreshed.status_code == 200
        headers = {"X-CSRF-Token": refreshed.json()["data"]["csrf_token"]}
        result = client.get(profile, headers=headers).json()["data"]
        for field, value in payload.items():
            if field not in {"profile_version", "experiences"}:
                assert result[field] == value
        assert result["experiences"][0] == payload["experiences"][0]
        assert result["experiences"][1]["organization"] == "Company A"
        assert (
            client.patch(
                profile,
                headers=headers,
                json={"profile_version": 2, "allow_external_resume_processing": False},
            ).json()["data"]["allow_external_resume_processing"]
            is False
        )
        engine = create_database_engine(url, 2)
        try:
            with engine.connect() as connection:
                events = connection.execute(
                    text(
                        "SELECT granted, withdrawn_at IS NOT NULL, version FROM consent_records "
                        "WHERE user_id = :user_id AND consent_type = :kind ORDER BY recorded_at"
                    ),
                    {"user_id": a["id"], "kind": RESUME_CONSENT},
                ).all()
            assert events == [
                (True, True, RESUME_CONSENT_VERSION),
                (False, False, RESUME_CONSENT_VERSION),
            ]
        finally:
            engine.dispose()


def test_email_rate_limits_and_cross_origin_writes(accounts):
    client, messages, _ = accounts
    email = address()
    assert (
        client.post(
            f"{BASE}/auth/register",
            headers={"Origin": "https://elsewhere.example"},
            json={"email": email},
        ).status_code
        == 403
    )
    for _ in range(3):
        # Password reset remains available for existing email accounts.
        if not messages:
            assert verify(client, signup(client, messages, email)).status_code == 200
        assert (
            client.post(f"{BASE}/auth/password-reset/request", json={"email": email}).status_code
            == 202
        )
    assert (
        client.post(f"{BASE}/auth/password-reset/request", json={"email": email}).status_code == 429
    )
    assert len(messages) == 3


def test_email_links_keep_distinct_international_domains_and_local_destinations(accounts):
    client, messages, _ = accounts
    local = uuid4().hex
    emails = (f"{local}@faß.de", f"{local}@fass.de")
    for email in emails:
        assert verify(client, signup(client, messages, email)).status_code == 200
        registration = client.post(
            f"{BASE}/auth/password-reset/request", json={"email": email, "next_path": "/research"}
        )
        assert registration.status_code == 202
        assert messages[-1][1] == email
        link = urlsplit(messages[-1][3])
        assert parse_qs(link.query) == {"next": ["/research"]}
    first, second = [login(client, email).json()["data"] for email in emails]
    assert first["id"] != second["id"]
    assert (
        client.post(
            f"{BASE}/auth/password-reset/request",
            json={"email": emails[0], "next_path": "//elsewhere.example"},
        ).status_code
        == 422
    )


def test_admin_role_is_server_derived_and_expired_sessions_are_denied(accounts):
    client, messages, url = accounts

    @client.app.get("/_tests/admin")
    def check_admin(principal: Annotated[Principal, Depends(require_admin)]) -> dict[str, str]:
        return {"role": principal.role}

    email = address()
    assert (
        client.post(
            f"{BASE}/auth/register",
            json={"email": email, "role": "admin"},
        ).status_code
        == 422
    )
    assert verify(client, signup(client, messages, email)).status_code == 200
    assert login(client, email).status_code == 200
    assert client.get("/_tests/admin").status_code == 403
    engine = create_database_engine(url, 2)
    try:
        with engine.begin() as connection:
            connection.execute(
                text("UPDATE users SET role = 'admin' WHERE email = :email"),
                {"email": email},
            )
        assert client.get("/_tests/admin").json() == {"role": "admin"}
        with engine.begin() as connection:
            connection.execute(
                text(
                    "UPDATE auth_sessions SET expires_at = :expiry "
                    "WHERE user_id = (SELECT id FROM users WHERE email = :email)"
                ),
                {"email": email, "expiry": datetime.now(UTC) - timedelta(minutes=1)},
            )
        assert client.get("/_tests/admin").status_code == 401
        assert client.get(f"{BASE}/me").status_code == 401
    finally:
        engine.dispose()


def test_production_cookie_is_host_only_secure_and_not_cached(accounts):
    client, messages, url = accounts
    email = address()
    assert verify(client, signup(client, messages, email)).status_code == 200
    settings = Settings(
        _env_file=None,
        app_env="production",
        database_url=url,
        public_base_url="https://careeragent.example.com",
    )
    with TestClient(create_app(settings), base_url=settings.public_base_url) as production:
        result = login(production, email)
        assert result.status_code == 200
        cookie = result.headers["set-cookie"]
        assert cookie.startswith("__Host-careeragent_session=")
        assert "secure" in cookie.lower()
        assert "httponly" in cookie.lower()
        assert "domain=" not in cookie.lower()
        assert result.headers["cache-control"] == "no-store"
        profile = production.get(
            f"{BASE}/profile", headers={"X-CSRF-Token": result.json()["data"]["csrf_token"]}
        )
        assert profile.status_code == 200
        assert profile.headers["cache-control"] == "no-store"


def test_local_default_admin_has_valid_session_and_stays_disabled_outside_development(accounts):
    _, messages, url = accounts
    login_path = f"{BASE}/auth/login"
    options = f"{BASE}/auth/options"
    password = {"email": "admin", "password": "123456"}
    # The login alias is fixed, so repeated runs share its rate limit in the disposable database.
    engine = create_database_engine(url, 2)
    try:
        with engine.begin() as connection:
            connection.execute(
                text("DELETE FROM auth_rate_limits WHERE action = 'login' AND subject_hash = :key"),
                {"key": digest("subject:admin")},
            )
    finally:
        engine.dispose()
    settings = Settings(
        _env_file=None,
        app_env="development",
        database_url=url,
        dev_admin_password="123456",
        smtp_host="localhost",
    )
    with TestClient(create_app(settings)) as local:
        assert local.get(options).json()["data"] == {"dev_admin_login": True}
        assert local.post(login_path, json={**password, "password": "incorrect"}).status_code == 401
        signed_in = local.post(login_path, json=password)
        assert signed_in.status_code == 200, signed_in.json()
        assert signed_in.json()["data"]["role"] == "admin"
        assert local.get(f"{BASE}/me").json()["data"]["role"] == "admin"
        headers = {"X-CSRF-Token": signed_in.json()["data"]["csrf_token"]}
        assert local.get(f"{BASE}/profile", headers=headers).status_code == 200
        reserved = signed_in.json()["data"]["email"]
        assert (
            local.post(f"{BASE}/auth/password-reset/request", json={"email": reserved}).status_code
            == 202
        )
        assert messages == []
        for disabled in ("test", "production"):
            other = Settings(
                _env_file=None,
                app_env=disabled,
                database_url=url,
                dev_admin_password="123456",
                public_base_url="https://careeragent.example.com",
            )
            with TestClient(create_app(other), base_url=other.public_base_url) as closed:
                assert closed.get(options).json()["data"] == {"dev_admin_login": False}
                assert closed.post(login_path, json=password).status_code == 401
                assert (
                    closed.post(login_path, json={**password, "email": reserved}).status_code == 401
                )
                closed.cookies.set(
                    other.session_cookie_name, local.cookies.get(settings.session_cookie_name)
                )
                assert closed.get(f"{BASE}/me").status_code == 401


@pytest.mark.parametrize(
    ("app_env", "origin", "password"),
    [
        ("development", "http://127.0.0.1:5173", None),
        ("development", "https://careeragent.example.com", "123456"),
        ("staging", "https://localhost", "123456"),
        ("production", "https://192.168.1.97", "123456"),
        ("development", "http://0.0.0.0:5173", "123456"),
        ("development", "http://8.8.8.8:5173", "123456"),
        ("development", "http://198.18.0.1:5173", "123456"),
    ],
)
def test_dev_admin_option_requires_local_development(app_env, origin, password):
    settings = Settings(
        _env_file=None, app_env=app_env, public_base_url=origin, dev_admin_password=password
    )
    with TestClient(create_app(settings)) as client:
        assert client.get(f"{BASE}/auth/options").json()["data"] == {"dev_admin_login": False}


@pytest.mark.parametrize("host", ["192.168.1.97", "10.0.0.2", "172.16.0.2"])
def test_development_administrator_supports_lan_origins(host):
    settings = Settings(
        _env_file=None,
        app_env="development",
        public_base_url=f"http://{host}:5173",
        dev_admin_password="123456",
    )
    with TestClient(create_app(settings), base_url=settings.public_base_url) as client:
        assert client.get(f"{BASE}/auth/options").json()["data"] == {"dev_admin_login": True}
