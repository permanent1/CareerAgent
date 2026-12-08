import os
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from redis import Redis
from sqlalchemy import select, text, update
from sqlalchemy.exc import DBAPIError
from test_research_runtime import PASSWORD, run_async, runtime  # noqa: F401

from app.agent_engine import checkpoints
from app.db.accounts import Profile, User
from app.db.admin import DeletionRequest
from app.db.jobs import Job, JobSnapshot
from app.db.research import EnqueueOutbox, ResearchReport
from app.domain.accounts import AccountError
from app.services import account_data, research
from app.services.cn_job_feed import Feed, import_feed

API = "/api/v1"


def test_batch_verification_permissions_expiry_failures_and_audit(runtime, monkeypatch):  # noqa: F811
    _, factory, client, headers, admin, admin_headers, _ = runtime
    monkeypatch.setattr("app.integrations.job_files.JobFiles.put", lambda *args: None)
    first = data(
        admin.post(
            f"{API}/job-imports",
            headers=admin_headers,
            json={
                "text": "岗位职责：维护 Python 服务。\n任职要求：本科及以上学历。",
                "source_url": "https://careers.example.org/job/verification",
            },
        ),
        201,
    )
    path = f"{API}/admin/job-verifications"
    body = {"job_ids": [first["id"]], "mode": "mark"}
    assert client.post(path, headers=headers, json=body).status_code == 403
    admin_id = UUID(data(admin.get(f"{API}/me"))["id"])
    with factory.begin() as db:
        db.execute(update(User).where(User.id == admin_id).values(role="admin"))
    assert (
        data(admin.post(path, headers=admin_headers, json=body))["items"][0]["status"] == "verified"
    )
    assert (
        data(admin.get(f"{API}/jobs/{first['id']}", headers=admin_headers))["verification_status"]
        == "open_confirmed"
    )
    assert client.get(f"{API}/jobs/{first['id']}", headers=headers).status_code == 404
    for age, expected in [(13, "open_confirmed"), (15, "stale")]:
        with factory.begin() as db:
            db.execute(
                update(Job)
                .where(Job.id == UUID(first["id"]))
                .values(last_verified_at=datetime.now(UTC) - timedelta(days=age))
            )
        assert (
            data(admin.get(f"{API}/jobs/{first['id']}", headers=admin_headers))[
                "verification_status"
            ]
            == expected
        )
    monkeypatch.setattr("app.services.job_verification.check_job_link", lambda url: False)
    body["mode"] = "check"
    assert (
        data(admin.post(path, headers=admin_headers, json=body))["items"][0]["status"]
        == "unavailable"
    )
    after = data(admin.get(f"{API}/jobs/{first['id']}", headers=admin_headers))
    assert after["verification_status"] == "suspected_removed"
    assert datetime.fromisoformat(after["last_verified_at"]) < datetime.now(UTC) - timedelta(
        days=14
    )
    monkeypatch.setattr("app.services.job_verification.check_job_link", lambda url: True)
    assert (
        data(admin.post(path, headers=admin_headers, json=body))["items"][0]["status"] == "verified"
    )
    assert any(
        row["action"] == "job.verify" for row in data(admin.get(f"{API}/admin/audit"))["items"]
    )


def data(response, status=200):
    assert response.status_code == status, response.text
    return response.json()["data"]


def test_feedback_correction_and_source_governance_are_audited(runtime):  # noqa: F811
    started_at = datetime.now(UTC)
    _, factory, client, headers, admin, admin_headers, _ = runtime
    admin_id = UUID(data(admin.get(f"{API}/me"))["id"])
    assert admin.get(f"{API}/admin/dashboard").status_code == 403
    with factory.begin() as db:
        db.execute(update(User).where(User.id == admin_id).values(role="admin"))
    slug = f"ops-{uuid4().hex}"
    source_url = "https://careers.example.org/jobs/1"
    feed = Feed.model_validate(
        {
            "version": 1,
            "source": {
                "slug": slug,
                "name": slug,
                "homepage": "https://careers.example.org",
                "listing_hosts": ["careers.example.org"],
                "approval_reference": "test-only",
            },
            "jobs": [
                {
                    "id": "1",
                    "title": "服务端工程师",
                    "company_name": slug,
                    "country_code": "CN",
                    "location_text": "深圳",
                    "source_url": source_url,
                    "recruitment_url": "https://careers.example.org/apply/1",
                    "status": "open",
                    "verified_at": datetime.now(UTC),
                    "description": "岗位要求：掌握 Python，有服务开发经历。",
                }
            ],
        }
    )

    class Files:
        def put(self, *_):
            return None

    source = import_feed(factory.kw["bind"], feed, Files())
    job = data(client.get(f"{API}/jobs", params={"q": slug}))["items"][0]
    assert data(admin.get(f"{API}/admin/sources"))["items"]
    identifier = job["id"]
    feedback = data(
        client.post(
            f"{API}/feedback",
            headers=headers,
            json={
                "target_type": "job",
                "target_id": identifier,
                "category": "incorrect",
                "message": "职位标题与官方岗位名称不一致。",
            },
        ),
        201,
    )
    assert data(admin.get(f"{API}/feedback"))["items"] == []
    assert any(
        row["id"] == feedback["id"] for row in data(admin.get(f"{API}/admin/feedback"))["items"]
    )
    assert client.get(f"{API}/admin/jobs/{identifier}").status_code == 403
    reviewed = data(admin.get(f"{API}/admin/jobs/{identifier}"))
    evidence = next(item for item in reviewed["evidence"] if item["field_name"] == "skills")
    correction = {
        "reason": "核对公开招聘网页和字段证据。",
        "title": "服务端研发工程师",
        "evidence_reviews": {evidence["id"]: "rejected"},
        "expected_snapshot_id": reviewed["snapshot_id"],
    }
    assert admin.patch(f"{API}/admin/jobs/{identifier}", json=correction).status_code == 403
    corrected = data(
        admin.patch(f"{API}/admin/jobs/{identifier}", headers=admin_headers, json=correction)
    )
    assert corrected["snapshot_id"] != reviewed["snapshot_id"]
    assert corrected["title"] == correction["title"] and corrected["source_url"] == source_url
    assert (
        data(client.get(f"{API}/jobs/{identifier}/history"))["versions"][1]["id"]
        == reviewed["snapshot_id"]
    )
    visible = data(client.get(f"{API}/jobs/{identifier}"))["evidence"]
    assert any(item["extraction_method"] == "admin_reviewed" for item in visible)
    assert not any(item["field_name"] == "skills" for item in visible)
    assert (
        admin.patch(
            f"{API}/admin/jobs/{identifier}", headers=admin_headers, json=correction
        ).status_code
        == 409
    )
    review = {"status": "resolved", "reason": "已核对并更正岗位标题。"}
    data(admin.patch(f"{API}/admin/feedback/{feedback['id']}", headers=admin_headers, json=review))
    assert data(client.get(f"{API}/feedback"))["items"][0]["resolution_note"] == review["reason"]
    assert (
        client.post(
            f"{API}/events/official-application-click", json={"job_id": identifier}
        ).status_code
        == 204
    )
    assert any(
        row["event_name"] == "official_application_clicked"
        for row in data(admin.get(f"{API}/admin/dashboard"))["events"]
    )
    resource = data(admin.get(f"{API}/admin/resources"))["items"][0]
    assert resource["review_status"] == "approved"
    resource_ticket = data(
        client.post(
            f"{API}/feedback",
            headers=headers,
            json={
                "target_type": "resource",
                "target_id": resource["id"],
                "category": "invalid",
                "message": "需要核查资源是否仍可访问。",
            },
        ),
        201,
    )
    resource_path = f"{API}/admin/resources/{resource['id']}"
    assert (
        admin.patch(
            resource_path,
            headers=admin_headers,
            json={"status": "approved", "url": "javascript:alert(1)", "reason": "检查危险协议"},
        ).status_code
        == 422
    )
    data(
        admin.patch(
            resource_path,
            headers=admin_headers,
            json={"status": "disabled", "reason": "核查中暂时停用资源。"},
        )
    )
    data(
        admin.patch(
            resource_path,
            headers=admin_headers,
            json={"status": "approved", "reason": "确认资源公开可访问。"},
        )
    )
    data(
        admin.patch(
            f"{API}/admin/jobs/{identifier}",
            headers=admin_headers,
            json={
                "reason": "下架受投诉内容",
                "expected_snapshot_id": corrected["snapshot_id"],
                "hidden": True,
            },
        )
    )
    assert (
        client.get(f"{API}/jobs/{identifier}/snapshots/{reviewed['snapshot_id']}").status_code
        == 404
    )
    assert not data(client.get(f"{API}/jobs", params={"q": slug}))["items"]
    data(
        admin.patch(
            f"{API}/admin/sources/{source.source_id}",
            headers=admin_headers,
            json={"enabled": False, "reason": "暂停源以核实其许可。"},
        )
    )
    action_log = data(admin.get(f"{API}/admin/audit"))["items"]
    targets = {
        identifier,
        feedback["id"],
        resource["id"],
        resource_ticket["id"],
        str(source.source_id),
    }
    action_log = [
        entry
        for entry in action_log
        if entry["target_id"] in targets
        and datetime.fromisoformat(entry["created_at"]) >= started_at
    ]
    assert {"job.review", "feedback.review", "source.set_enabled", "resource.review"} <= {
        entry["action"] for entry in action_log
    }
    assert all(entry["actor_user_id"] == str(admin_id) for entry in action_log)
    with pytest.raises(DBAPIError, match="append-only"), factory.begin() as db:
        db.execute(text("UPDATE admin_audit_logs SET reason = 'forbidden'"))


def test_account_export_and_retryable_deletion_revoke_all_private_access(runtime, monkeypatch):  # noqa: F811
    settings, factory, client, headers, other, other_headers, owner = runtime
    with factory.begin() as db:
        db.add(Profile(user_id=owner))
    stored = {}
    monkeypatch.setattr(
        "app.integrations.job_files.JobFiles.put",
        lambda _self, key, body, _mime: stored.update({key: body}),
    )
    job = data(
        client.post(
            f"{API}/job-imports",
            headers=headers,
            json={"text": "职位名称：私有研发岗位\n熟悉 Python 和关系数据库。"},
        ),
        201,
    )
    resume = data(
        client.post(
            f"{API}/resumes",
            headers=headers,
            json={"text": "技术技能：Python、SQL。\n在本地开发个人学习站点，独立完成测试。"},
        ),
        201,
    )
    app = data(client.post(f"{API}/applications", headers=headers, json={"job_id": job["id"]}), 201)
    catalog = data(client.get(f"{API}/learning/catalog"))["items"]
    session = data(
        client.post(f"{API}/learning/skills/{catalog[0]['id']}/sessions", headers=headers), 201
    )
    run = data(
        client.post(f"{API}/research/runs", headers=headers, json={"kind": "runtime_check"}), 202
    )
    run_id = UUID(run["run_id"])
    run_async(checkpoints.initialize(settings))
    with factory.begin() as db:
        db.add(
            ResearchReport(
                run_id=run_id,
                user_id=owner,
                title="私有报告",
                summary="测试报告",
                report_body={},
                snapshot_ids=[],
                prompt_version="test",
                graph_version="test",
            )
        )
        db.execute(
            text("""
            INSERT INTO careeragent_checkpoints.checkpoint_blobs
                (thread_id, checkpoint_ns, channel, version, type, blob)
            VALUES (:id, '', 'test-only', '1', 'bytes', 'abc')
        """),
            {"id": str(run_id)},
        )
        outbox = db.scalars(select(EnqueueOutbox).where(EnqueueOutbox.aggregate_id == run_id)).one()
        queue, event_key = outbox.queue_name, outbox.event_key
    redis_url = os.getenv("CAREERAGENT_TEST_REDIS_URL")
    if redis_url:
        with Redis.from_url(redis_url) as redis:
            redis.zadd(queue, {event_key: 9999999999999})
            redis.set(f"arq:job:{event_key}", "test-only")
    else:
        monkeypatch.setattr(account_data, "_remove_queue", lambda *_: None)
    private_paths = [
        f"/jobs/{job['id']}",
        f"/resumes/{resume['id']}",
        f"/resumes/{resume['id']}/file",
        f"/research/runs/{run_id}/events",
        f"/research/runs/{run_id}/report",
        f"/learning/tutor/{session['id']}",
        f"/applications/{app['id']}",
    ]
    for path in private_paths:
        assert other.get(API + path, headers=other_headers).status_code == 404
    exported = data(client.get(f"{API}/account/export"))["records"]
    assert exported["resumes"][0]["id"] == resume["id"]
    assert exported["research_reports"][0]["title"] == "私有报告"
    assert exported["job_snapshots"][0]["id"] == job["current_snapshot_id"]
    assert (
        "file_object_key" not in exported["resumes"][0]
        and "password_hash" not in exported["users"][0]
    )
    assert data(other.get(f"{API}/account/export"))["records"]["jobs"] == []
    delete_path = f"{API}/account/delete-request"
    confirm = {"confirmation": "删除我的账户"}
    assert (
        client.post(delete_path, headers=headers, json={**confirm, "password": "wrong"}).status_code
        == 403
    )
    old_session = client.cookies.get(settings.session_cookie_name)
    receipt = data(
        client.post(delete_path, headers=headers, json={**confirm, "password": PASSWORD}), 202
    )
    client.cookies.set(settings.session_cookie_name, old_session)
    for path in private_paths:
        assert client.get(API + path, headers=headers).status_code in {401, 404}
    assert client.get(f"{API}/account/export").status_code == 401
    with factory() as db:
        assert not research.current_delivery(db, run_id, 1)
    check_path = f"{delete_path}/{receipt['id']}"
    assert other.get(check_path, headers={"X-Deletion-Token": "X" * 43}).status_code == 404
    token = {"X-Deletion-Token": receipt["status_token"]}
    assert data(other.get(check_path, headers=token))["status"] == "pending"

    def fail_once(_self, key):
        raise AccountError(503, "TEST_STORAGE_UNAVAILABLE", "模拟对象存储故障")

    monkeypatch.setattr("app.integrations.resume_files.ResumeFiles.delete", fail_once)
    account_data.process_due(factory, settings)
    assert data(other.get(check_path, headers=token))["error_code"] == "FILE_STORAGE_UNAVAILABLE"
    with factory.begin() as db:
        db.execute(
            update(DeletionRequest)
            .where(DeletionRequest.id == UUID(receipt["id"]))
            .values(next_attempt_at=datetime.now(UTC) - timedelta(seconds=1))
        )
    monkeypatch.setattr(
        "app.integrations.resume_files.ResumeFiles.delete", lambda _self, key: stored.pop(key, None)
    )
    account_data.process_due(factory, settings)
    assert data(other.get(check_path, headers=token))["status"] == "completed"
    assert stored == {}
    with factory() as db:
        assert db.get(User, owner) is None
        assert db.get(Job, UUID(job["id"])) is None
        assert db.get(JobSnapshot, UUID(job["current_snapshot_id"])) is None
        assert not db.scalar(
            text(
                "SELECT count(*) FROM careeragent_checkpoints.checkpoint_blobs WHERE thread_id=:id"
            ),
            {"id": str(run_id)},
        )
    if redis_url:
        with Redis.from_url(redis_url) as redis:
            assert redis.zscore(queue, event_key) is None and not redis.exists(
                f"arq:job:{event_key}"
            )
