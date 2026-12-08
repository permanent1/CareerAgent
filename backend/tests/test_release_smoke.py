import asyncio
import os
from contextlib import closing
from datetime import UTC, date, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError
from sqlalchemy import update
from test_research_runtime import payloads, run_async, runtime  # noqa: F401

from app.agent_engine import checkpoints
from app.core.config import Settings
from app.db.accounts import Profile
from app.db.research import ResearchRun
from app.integrations.job_files import JobFiles
from app.object_backup import backup, restore
from app.release_check import report
from app.services.admin import dashboard
from app.services.cn_job_feed import Feed, import_feed
from app.workers.runtime import run

API = "/api/v1"


def test_invalid_release_settings_do_not_log_input_values(monkeypatch, capsys):
    from app.release_check import main

    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("PUBLIC_BASE_URL", "http://example.com")
    monkeypatch.setenv("LLM_API_KEY", "synthetic-config-redaction-marker")
    with pytest.raises(ValidationError) as failure:
        Settings()
    assert "synthetic-config-redaction-marker" not in str(failure.value)
    with pytest.raises(SystemExit) as result:
        main()
    assert result.value.code == 1
    assert capsys.readouterr().out == '{"checks": {"settings": "invalid"}}\n'


@pytest.fixture
def release_storage():
    if os.getenv("CAREERAGENT_RELEASE_SMOKE") != "true":
        pytest.skip("Set CAREERAGENT_RELEASE_SMOKE=true for the disposable real dependency smoke")
    config = Settings()
    client = JobFiles(config)._client()
    with closing(client):
        source, target = (f"careeragent-test-{uuid4().hex}" for _ in range(2))
        client.create_bucket(Bucket=source)
        client.create_bucket(Bucket=target)
        try:
            yield config, client, source, target
        finally:
            for bucket in (source, target):
                for page in client.get_paginator("list_objects_v2").paginate(Bucket=bucket):
                    for item in page.get("Contents", []):
                        client.delete_object(Bucket=bucket, Key=item["Key"])
                client.delete_bucket(Bucket=bucket)


def data(response, status=200):
    assert response.status_code == status, response.json().get("error")
    return response.json()["data"]


def test_private_object_backup_restores_bytes_and_content_type(release_storage, tmp_path):
    _, client, source, target = release_storage
    samples = {
        "resumes/example/one": (b"private resume", "text/plain"),
        "jobs/example/1/snapshot": (b'{"title":"test-only"}', "application/json"),
    }
    for key, (body, content_type) in samples.items():
        client.put_object(Bucket=source, Key=key, Body=body, ContentType=content_type)
    directory = tmp_path / "objects"
    assert backup(client, source, directory) == len(samples)
    payload = next(path for path in directory.iterdir() if len(path.name) == 64)
    correct = payload.read_bytes()
    payload.write_bytes(b"?" * len(correct))
    with pytest.raises(ValueError, match="checksum mismatch"):
        restore(client, target, directory)
    assert not client.list_objects_v2(Bucket=target).get("Contents")
    payload.write_bytes(correct)
    assert restore(client, target, directory) == len(samples)
    for key, (body, content_type) in samples.items():
        response = client.get_object(Bucket=target, Key=key)
        with closing(response["Body"]) as stream:
            assert stream.read() == body
        assert response["ContentType"] == content_type
    with pytest.raises(ValueError, match="must be empty"):
        restore(client, target, directory)


def test_job_search_to_research_learning_application_and_notice(runtime, release_storage):  # noqa: F811
    settings, factory, client, headers, other, other_headers, owner = runtime
    external, _, bucket, _ = release_storage
    assert settings.redis_url is not None, "Set CAREERAGENT_TEST_REDIS_URL to a dedicated Redis DB"
    for field in (
        "object_storage_endpoint",
        "object_storage_region",
        "object_storage_access_key",
        "object_storage_secret_key",
    ):
        setattr(settings, field, getattr(external, field))
    settings.object_storage_bucket = bucket
    settings.research_scheduler_interval_seconds = 0.25
    with factory.begin() as db:
        db.add(Profile(user_id=owner, education_level="bachelor", graduation_year=2027))
    run_async(checkpoints.initialize(settings))
    assert all(value == "ok" for value in report(settings)["checks"].values())

    marker = uuid4().hex
    company = f"测试公司-{marker}"
    source_url = "https://careers.example.org/position/verification"
    official = "https://careers.example.org/apply/verification"

    def feed(description: str, status: str) -> Feed:
        return Feed.model_validate(
            {
                "version": 1,
                "source": {
                    "slug": f"release-{marker}",
                    "name": company,
                    "homepage": "https://careers.example.org",
                    "listing_hosts": ["careers.example.org"],
                    "approval_reference": "isolated fixture",
                },
                "jobs": [
                    {
                        "id": "stage-10",
                        "title": "后端开发工程师",
                        "company_name": company,
                        "country_code": "CN",
                        "location_text": "深圳",
                        "employment_type": "full_time",
                        "job_category": "backend",
                        "source_url": source_url,
                        "recruitment_url": official,
                        "description": description,
                        "verified_at": datetime.now(UTC),
                        "status": status,
                    }
                ],
            }
        )

    def sync(description: str, status: str = "open") -> int:
        result = import_feed(factory.kw["bind"], feed(description, status), JobFiles(settings))
        assert result is not None and result.status == "succeeded"
        return result.changed_count

    jd = "岗位职责：搭建后端服务。\n任职要求：\n- 本科及以上学历\n- 熟悉 Python 和 Redis"
    assert sync(jd) == 1
    assert sync(jd) == 0
    job = data(client.get(f"{API}/jobs", params={"q": company, "scope": "public"}))["items"][0]
    assert job["source_url"] == source_url and job["verification_status"] == "open_confirmed"
    identifier, snapshot = job["id"], job["current_snapshot_id"]
    match = data(client.post(f"{API}/jobs/{identifier}/match", headers=headers))
    assert match["eligibility"] == "eligible" and match["reasons"]
    data(client.put(f"{API}/saved-jobs/{identifier}", headers=headers))
    assert data(other.get(f"{API}/saved-jobs"))["items"] == []

    accepted = data(
        client.post(
            f"{API}/research/runs",
            headers=headers,
            json={
                "job_ids": [identifier],
                "question": "分析这个后端岗位的硬性条件和技术栈。",
                "scope": "public",
                "include_profile": True,
            },
        ),
        202,
    )
    with factory.begin() as db:
        db.execute(
            update(ResearchRun)
            .where(ResearchRun.id == UUID(accepted["run_id"]))
            .values(created_at=datetime.now(UTC) - timedelta(minutes=6))
        )
        assert "RESEARCH_QUEUE_DELAYED" in dashboard(db).alerts

    async def work():
        scheduler = asyncio.create_task(run("scheduler", settings))
        worker = asyncio.create_task(run("worker", settings))
        try:
            async with asyncio.timeout(25):
                while True:
                    run_state = data(client.get(accepted["status_url"]))
                    if run_state["status"] not in {"queued", "running", "recovery_pending"}:
                        assert run_state["status"] == "succeeded", run_state["error_code"]
                        break
                    await asyncio.sleep(0.25)
                report_data = data(client.get(accepted["status_url"] + "/report"))
                assert report_data["sources"][0]["snapshot_id"] == snapshot
                assert report_data["findings"] and report_data["evidence"]
                events = payloads(
                    client.get(accepted["events_url"], headers={"Last-Event-ID": "1"})
                )
                assert events[0]["seq"] > 1 and events[-1]["type"] == "run_succeeded"
                assert other.get(accepted["status_url"] + "/report").status_code == 404

                plan = data(
                    client.post(
                        f"{API}/learning/plans",
                        headers=headers,
                        json={
                            "saved_jobs": True,
                            "weekly_minutes": 180,
                            "target_date": (date.today() + timedelta(days=21)).isoformat(),
                        },
                    ),
                    201,
                )
                assert plan["items"] and plan["targets"][0]["snapshot_id"] == snapshot
                data(
                    client.patch(
                        f"{API}/learning/plans/{plan['id']}",
                        headers=headers,
                        json={
                            "expected_version": plan["version"],
                            "confirm": True,
                        },
                    )
                )
                application = data(
                    client.post(
                        f"{API}/applications", headers=headers, json={"job_id": identifier}
                    ),
                    201,
                )
                assert application["recruitment_url"] == official
                path = f"{API}/applications/{application['id']}"
                data(
                    client.patch(
                        path,
                        headers=headers,
                        json={
                            "expected_version": application["version"],
                            "stage": "submitted",
                            "notes": "隔离环境流转测试",
                            "applied_on": date.today().isoformat(),
                        },
                    )
                )
                assert data(client.get(path))["history"][-1]["to_stage"] == "submitted"
                assert other.get(path, headers=other_headers).status_code == 404
                data(
                    client.post(
                        f"{API}/subscriptions",
                        headers=headers,
                        json={
                            "target_job_id": identifier,
                            "frequency": "instant",
                        },
                    ),
                    201,
                )
                assert sync(jd, status="closed") == 1
                assert sync(jd, status="closed") == 0
                while True:
                    notices = data(client.get(f"{API}/notifications"))
                    if notices["items"]:
                        assert len(notices["items"]) == 1
                        notice = notices["items"][0]
                        assert notice["change_type"] == "closed_confirmed"
                        assert notice["source_url"] == source_url
                        assert notice["snapshot_id"] == snapshot
                        break
                    await asyncio.sleep(0.25)
                assert data(client.get(path))["recruitment_url"] is None
                assert data(other.get(f"{API}/notifications"))["items"] == []
        finally:
            for task in (scheduler, worker):
                task.cancel()
            await asyncio.gather(scheduler, worker, return_exceptions=True)

    run_async(work())
