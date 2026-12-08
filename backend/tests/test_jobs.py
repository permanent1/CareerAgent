import os
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from test_accounts import signup

from app.core.config import Settings
from app.domain.accounts import AccountError
from app.main import create_app

API = "/api/v1"
PASSWORD = "private-job-test-password"
JD = """岗位名称：后端开发实习生
公司：测试研发公司
工作地点：上海
岗位职责：
- 维护 Python 服务和 PostgreSQL 数据库。
任职要求：
- 本科及以上学历，2027 届毕业，熟悉 Python、Redis。
"""


@pytest.fixture
def jobs(monkeypatch):
    db = os.getenv("CAREERAGENT_TEST_DATABASE_URL")
    if not db:
        pytest.skip("Requires a migrated disposable PostgreSQL database")
    messages = []
    stored = {}
    monkeypatch.setattr("app.integrations.mail.send_mail", lambda *args: messages.append(args))
    # Capture objects locally while keeping the database, permissions and transaction paths real.
    monkeypatch.setattr(
        "app.integrations.job_files.JobFiles.put",
        lambda _store, key, data, _mime: stored.__setitem__(key, data),
        raising=False,
    )
    app = create_app(
        Settings(_env_file=None, app_env="test", database_url=db, smtp_host="localhost")
    )
    with TestClient(app) as first, TestClient(app) as second:

        def auth(client):
            email = f"{uuid4().hex}@example.com"
            token = signup(client, messages, email)
            body = {"token": token, "password": PASSWORD}
            assert client.post(API + "/auth/email/verify", json=body).status_code == 200
            response = client.post(API + "/auth/login", json={"email": email, "password": PASSWORD})
            return {"X-CSRF-Token": response.json()["data"]["csrf_token"]}

        yield first, auth(first), second, auth(second), stored


def test_manual_job_contract_is_mounted():
    app = create_app(Settings(_env_file=None, app_env="test"))
    assert API + "/job-imports" in app.openapi()["paths"]
    assert API + "/jobs/{job_id}/snapshots/{snapshot_id}" in app.openapi()["paths"]


def test_private_text_import_dedup_evidence_and_combinations(jobs):
    first, a, second, b, storage = jobs
    response = first.post(API + "/job-imports", headers=a, json={"text": JD})
    assert response.status_code in {200, 201}, response.json()
    job = response.json()["data"]
    assert job["visibility"] == "private"
    assert job["title"] == "后端开发实习生"
    assert job["source_kind"] == "user_text"
    assert job["verification_status"] == "unverified"
    assert job["posted_at"] is None and job["last_verified_at"] is None
    assert job["degree_requirement"] == "bachelor" and job["graduation_year"] == 2027
    assert {"Python", "Redis"}.issubset(job["skills"])
    assert any(
        e["field_name"] == "skills" and "Redis" in e["source_excerpt"] for e in job["evidence"]
    )
    assert list(storage.values()) == [JD.strip().encode()]
    same = first.post(API + "/job-imports", headers=a, json={"text": JD}).json()["data"]
    assert same["id"] == job["id"] and len(storage) == 1
    lookup = API + "/jobs/" + job["id"]
    version = lookup + "/snapshots/" + job["current_snapshot_id"]
    for endpoint in (lookup, lookup + "/history", version):
        assert second.get(endpoint, headers=b).status_code == 404
        assert first.get(endpoint).status_code == 404
        assert first.get(endpoint, headers=a).status_code == 200
    assert first.get(version, headers=a).json()["data"]["description"] == JD.strip()
    assert first.get(lookup + "/history", headers=a).json()["data"]["versions"][0]["version"] == 1
    criteria = {
        "q": "后端",
        "city": "上海",
        "graduation_year": 2027,
        "degree": "bachelor",
        "skill": "Python",
        "scope": "private",
    }
    page = first.get(API + "/jobs", params=criteria, headers=a).json()["data"]
    assert page["total"] == 1 and page["semantic_status"] == "keyword_only"
    assert second.get(API + "/jobs", params=criteria, headers=b).json()["data"]["total"] == 0
    assert (
        first.get(API + "/jobs", params={**criteria, "city": "深圳"}, headers=a).json()["data"][
            "total"
        ]
        == 0
    )
    assert first.get(API + "/jobs", params={"scope": "private"}).status_code == 401


def test_link_has_safe_paste_fallback_and_checks_origin(jobs):
    first, a, _, _, _ = jobs
    result = first.post(
        API + "/job-imports", headers=a, json={"source_url": "https://127.0.0.1/jobs"}
    )
    assert result.status_code == 422
    assert result.json()["error"]["code"] == "JOB_LINK_UNAVAILABLE"
    assert (
        first.post(
            API + "/job-imports",
            headers={**a, "Origin": "https://other.example"},
            json={"text": JD},
        ).status_code
        == 403
    )
    imported = first.post(
        API + "/job-imports",
        headers=a,
        json={"source_url": "https://careers.example.com/job/123", "text": JD},
    )
    assert imported.json()["data"]["source_kind"] == "user_link"


def test_private_import_retains_distinct_recruitment_portal_links(jobs):
    first, headers, _, _, storage = jobs
    ids = set()
    for identifier in ("first", "second"):
        url = f"https://careers.example.com/social/company#/job/{identifier}"
        result = first.post(
            API + "/job-imports", headers=headers, json={"text": JD, "source_url": url}
        )
        assert result.status_code == 201
        job = result.json()["data"]
        assert job["source_url"] == url
        ids.add(job["id"])
    assert len(ids) == len(storage) == 2


def test_link_reimport_versions_changes_and_snapshot_failure_rolls_back(jobs, monkeypatch):
    first, a, _, _, storage = jobs
    url = "https://careers.example.com/job/versioned"
    body = {"source_url": url, "text": JD}
    initial = first.post(API + "/job-imports", headers=a, json=body).json()["data"]
    new_jd = JD.replace("Redis", "Kafka")
    updated = first.post(API + "/job-imports", headers=a, json={**body, "text": new_jd}).json()[
        "data"
    ]
    assert (
        updated["id"] == initial["id"]
        and updated["current_snapshot_id"] != initial["current_snapshot_id"]
    )
    assert len(storage) == 2
    path = API + "/jobs/" + updated["id"]
    history = first.get(path + "/history", headers=a).json()["data"]
    assert [version["version"] for version in history["versions"]] == [2, 1]
    assert history["changes"][0]["change_type"] == "updated"
    assert "Kafka" in history["changes"][0]["diff_summary"]["description"]["after"]
    assert (
        first.get(path + "/snapshots/" + initial["current_snapshot_id"], headers=a).json()["data"][
            "description"
        ]
        == JD.strip()
    )

    def unavailable(*_):
        raise AccountError(503, "JOB_SNAPSHOT_UNAVAILABLE", "Storage unavailable")

    monkeypatch.setattr("app.integrations.job_files.JobFiles.put", unavailable)
    aborted = first.post(
        API + "/job-imports", headers=a, json={**body, "text": JD.replace("Redis", "Docker")}
    )
    assert aborted.status_code == 503
    assert (
        first.get(path, headers=a).json()["data"]["current_snapshot_id"]
        == updated["current_snapshot_id"]
    )


def test_saved_searches_are_bound_to_account(jobs):
    first, a, second, b, _ = jobs
    path = API + "/saved-searches"
    response = first.post(path, headers=a, json={"name": "上海后端", "filters": {"city": "上海"}})
    assert response.status_code in {200, 201}, response.json()
    saved = response.json()["data"]
    assert first.get(path, headers=a).json()["data"]["items"][0]["filters"]["city"] == "上海"
    assert second.get(path, headers=b).json()["data"]["items"] == []
    assert second.delete(path + "/" + saved["id"], headers=b).status_code == 404
    assert first.delete(path + "/" + saved["id"], headers=a).status_code == 200
