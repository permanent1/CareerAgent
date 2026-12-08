import json
import logging
import socket
from uuid import UUID

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app


@pytest.fixture
def client() -> TestClient:
    # An empty environment ensures local credentials are never used in tests.
    return TestClient(create_app(Settings(_env_file=None, _env_prefix="CAREERAGENT_EMPTY_TEST_")))


def test_liveness_does_not_require_dependencies(client: TestClient) -> None:
    response = client.get("/health/live")

    assert response.status_code == 200
    assert response.json()["data"] == {"status": "alive"}
    request_id = response.headers["x-request-id"]
    assert UUID(request_id).version == 4
    assert response.json()["meta"] == {"request_id": request_id}


def test_missing_dependencies_report_unavailable(client: TestClient) -> None:
    response = client.get("/health/ready")

    assert response.status_code == 503
    error = response.json()["error"]
    assert error["code"] == "DEPENDENCY_UNAVAILABLE"
    assert error["request_id"] == response.headers["x-request-id"]
    assert error["details"]["checks"] == {
        "postgres": "unconfigured",
        "redis": "unconfigured",
        "object_storage": "unconfigured",
    }


def test_readiness_checks_all_dependencies(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.services import health

    monkeypatch.setattr(health, "check_postgres", lambda _: None)
    monkeypatch.setattr(health, "check_redis", lambda _: None)
    monkeypatch.setattr(health, "check_object_storage", lambda _: None)
    settings = Settings(
        _env_file=None,
        database_url="postgresql+psycopg://user:secret@127.0.0.1/careeragent",
        redis_url="redis://127.0.0.1:6379/0",
        object_storage_endpoint="http://127.0.0.1:9000",
        object_storage_access_key="test-key",
        object_storage_secret_key="test-secret",
    )
    client = TestClient(create_app(settings))

    assert client.get("/health/ready").json()["data"] == {
        "status": "ready",
        "checks": {"postgres": "ok", "redis": "ok", "object_storage": "ok"},
    }

    def fail(_: Settings) -> None:
        raise ConnectionError("private connection information")

    monkeypatch.setattr(health, "check_redis", fail)
    response = client.get("/health/ready")
    assert response.status_code == 503
    assert response.json()["error"]["details"]["checks"]["redis"] == "unavailable"
    assert "private connection information" not in response.text


def test_configured_dependencies_without_listeners_return_unavailable() -> None:
    # Reserve a loopback port without listening so the real clients are refused reliably.
    with socket.socket() as port_reservation:
        port_reservation.bind(("127.0.0.1", 0))
        address = f"127.0.0.1:{port_reservation.getsockname()[1]}"
        settings = Settings(
            _env_file=None,
            database_url=f"postgresql+psycopg://user:secret@{address}/careeragent",
            redis_url=f"redis://{address}/0",
            object_storage_endpoint=f"http://{address}",
            object_storage_access_key="test-key",
            object_storage_secret_key="test-secret",
            health_timeout_seconds=1,
        )
        client = TestClient(create_app(settings))

        ready = client.get("/health/ready")
        assert ready.status_code == 503
        assert ready.json()["error"]["details"]["checks"] == {
            "postgres": "unavailable",
            "redis": "unavailable",
            "object_storage": "unavailable",
        }
        assert client.get("/health/live").status_code == 200


def test_versioned_status_is_in_openapi(client: TestClient) -> None:
    response = client.get("/api/v1/status")

    assert response.json()["data"] == {"service": "careeragent-api", "status": "available"}
    routes = client.get("/openapi.json").json()["paths"]
    assert "200" in routes["/api/v1/status"]["get"]["responses"]
    assert "503" in routes["/health/ready"]["get"]["responses"]


def test_errors_share_contract_and_keep_http_headers(client: TestClient) -> None:
    @client.app.get("/needs-auth")
    def needs_auth() -> None:
        raise HTTPException(401, "Authentication required", {"WWW-Authenticate": "Bearer"})

    for path, status, code in (
        ("/missing", 404, "NOT_FOUND"),
        ("/needs-auth", 401, "UNAUTHENTICATED"),
    ):
        response = client.get(path)
        assert response.status_code == status
        error = response.json()["error"]
        assert error["code"] == code
        assert error["request_id"] == response.headers["x-request-id"]

    assert client.get("/needs-auth").headers["www-authenticate"] == "Bearer"


def test_validation_errors_hide_raw_inputs(client: TestClient) -> None:
    @client.app.get("/needs-number")
    def needs_number(count: int) -> int:
        return count

    response = client.get("/needs-number", params={"count": "private-input"})

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"
    assert "private-input" not in response.text


def test_unhandled_errors_are_sanitized_and_request_log_is_json(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    @client.app.get("/broken")
    def broken() -> None:
        raise RuntimeError("private-error")

    with caplog.at_level(logging.INFO, logger="careeragent.http"):
        response = client.get("/broken?token=private-query")

    assert response.status_code == 500
    assert response.json()["error"]["code"] == "INTERNAL_ERROR"
    assert "private-error" not in response.text
    record = json.loads(caplog.records[-1].getMessage())
    assert record["request_id"] == response.headers["x-request-id"]
    assert record["status_code"] == 500
    assert "private-query" not in str(record)
    assert "private-error" not in str(record)
