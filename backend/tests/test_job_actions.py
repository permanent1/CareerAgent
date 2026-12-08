import asyncio
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError
from sqlalchemy import select, update
from test_research_runtime import run_async, runtime  # noqa: F401

from app.db.job_actions import JobNotification
from app.db.jobs import JobSource
from app.services.cn_job_feed import Feed, import_feed
from app.workers.job_ingestion import refresh_approved_feed
from app.workers.runtime import run

API = "/api/v1"


def test_stage_notes_survive_progress_and_preserve_other_stages(accounts):
    _, _, client, headers, other, other_headers, _ = accounts
    created = result(
        client.post(
            f"{API}/applications",
            headers=headers,
            json={
                "manual_company_name": "阶段备注验收企业",
                "manual_job_title": "后端工程师",
                "stage_notes": {"preparing": {"reflection": "补充项目经历"}},
            },
        ),
        201,
    )
    path = f"{API}/applications/{created['id']}"
    assessment = {
        "knowledge_points": "操作系统\n数据库索引",
        "coding_questions": "LRU\nclass Cache:\n    pass",
    }
    result(
        client.patch(
            path,
            headers=headers,
            json={
                "expected_version": 1,
                "stage": "assessment",
                "stage_notes": {"assessment": assessment},
            },
        )
    )
    result(
        client.patch(
            path,
            headers=headers,
            json={
                "expected_version": 2,
                "stage": "interview",
                "stage_notes": {"interview": {"interview_questions": "一面：线程池如何设计？"}},
            },
        )
    )
    assert other.get(path).status_code == 404
    assert (
        other.patch(
            path,
            headers=other_headers,
            json={
                "expected_version": 3,
                "stage_notes": {"interview": {"reflection": "越权"}},
            },
        ).status_code
        == 404
    )
    assert (
        client.patch(
            path,
            headers=headers,
            json={
                "expected_version": 2,
                "stage_notes": {"assessment": {"reflection": "旧版本"}},
            },
        ).status_code
        == 409
    )
    result(
        client.patch(
            path,
            headers=headers,
            json={
                "expected_version": 3,
                "stage_notes": {"assessment": {"reflection": "复习索引失效"}},
            },
        )
    )
    reread = result(client.get(path))
    assert reread["stage_notes"]["preparing"]["reflection"] == "补充项目经历"
    assert reread["stage_notes"]["assessment"]["coding_questions"] == assessment["coding_questions"]
    assert reread["stage_notes"]["assessment"]["reflection"] == "复习索引失效"
    assert reread["stage_notes"]["interview"]["interview_questions"] == "一面：线程池如何设计？"
    result(
        client.patch(
            path,
            headers=headers,
            json={
                "expected_version": 4,
                "stage_notes": {"assessment": {"reflection": ""}},
                "is_archived": True,
            },
        )
    )
    assert (
        result(client.get(path))["stage_notes"]["assessment"]["knowledge_points"]
        == assessment["knowledge_points"]
    )
    assert (
        client.patch(
            path,
            headers=headers,
            json={
                "expected_version": 5,
                "stage_notes": {"unknown_stage": {"reflection": "无效"}},
            },
        ).status_code
        == 422
    )


@pytest.fixture
def accounts(runtime, monkeypatch):  # noqa: F811 - imported fixture
    monkeypatch.setattr("app.integrations.job_files.JobFiles.put", lambda *args: None)
    return runtime


def result(response, code=200):
    assert response.status_code == code, response.text
    return response.json()["data"]


def test_saved_job_and_both_application_origins_are_private_and_durable(accounts):
    _, _, client, headers, other, other_headers, _ = accounts
    job = result(
        client.post(
            f"{API}/job-imports",
            headers=headers,
            json={
                "text": "职位名称：后端工程师\n岗位要求：\n熟悉 Python 和 SQL。",
                "company_name": "本机样例企业",
            },
        ),
        201,
    )
    saved = f"{API}/saved-jobs/{job['id']}"
    assert not result(client.get(f"{API}/jobs/{job['id']}/actions"))["can_subscribe"]
    assert (
        client.post(
            f"{API}/subscriptions", headers=headers, json={"target_job_id": job["id"]}
        ).status_code
        == 422
    )
    assert other.put(saved, headers=other_headers).status_code == 404
    result(client.put(saved, headers=headers))
    result(client.put(saved, headers=headers))
    assert result(client.get(f"{API}/jobs/{job['id']}", headers=headers))["saved"]
    assert result(client.get(f"{API}/jobs?scope=private", headers=headers))["items"][0]["saved"]
    assert result(other.get(f"{API}/jobs?scope=private", headers=other_headers))["items"] == []
    assert other.get(f"{API}/jobs/{job['id']}", headers=other_headers).status_code == 404
    assert [row["job_id"] for row in result(client.get(f"{API}/saved-jobs"))["items"]] == [
        job["id"]
    ]
    assert result(other.get(f"{API}/saved-jobs"))["items"] == []
    graph = result(client.post(f"{API}/learning/graph", headers=headers, json={"saved_jobs": True}))
    assert graph["sources"][0]["job_id"] == job["id"]
    app = result(
        client.post(f"{API}/applications", headers=headers, json={"job_id": job["id"]}), 201
    )
    assert (
        client.post(f"{API}/applications", headers=headers, json={"job_id": job["id"]}).status_code
        == 409
    )
    manual = result(
        client.post(
            f"{API}/applications",
            headers=headers,
            json={
                "manual_company_name": "手动企业",
                "manual_job_title": "研发工程师",
                "notes": "私人备注",
            },
        ),
        201,
    )
    assert manual["job_id"] is None and manual["applied_on"] is None
    path = f"{API}/applications/{app['id']}"
    assert other.get(path).status_code == 404
    assert (
        other.patch(
            path, headers=other_headers, json={"expected_version": 1, "notes": "无权修改"}
        ).status_code
        == 404
    )
    edited = result(
        client.patch(
            path,
            headers=headers,
            json={
                "expected_version": 1,
                "stage": "interview",
                "applied_on": "2026-11-26",
                "notes": "一面后补材料",
            },
        )
    )
    assert edited["version"] == 2
    assert (
        client.patch(
            path, headers=headers, json={"expected_version": 1, "stage": "offer"}
        ).status_code
        == 409
    )
    result(
        client.patch(
            path,
            headers=headers,
            json={"expected_version": 2, "stage": "submitted", "change_note": "日期录入更正"},
        )
    )
    reread = result(client.get(path))
    assert reread["notes"] == "一面后补材料" and reread["applied_on"] == "2026-11-26"
    assert [event["to_stage"] for event in reread["history"]] == [
        "preparing",
        "interview",
        "submitted",
    ]
    assert reread["history"][-1]["note"] == "日期录入更正"
    result(client.delete(saved, headers=headers))
    assert not result(client.get(f"{API}/jobs/{job['id']}", headers=headers))["saved"]
    assert result(client.get(f"{API}/saved-jobs"))["items"] == []
    assert result(client.get(path))["stage"] == "submitted"


def test_verified_change_delivers_once_per_user_and_stops_after_unsubscribe(accounts, tmp_path):
    from app.services.job_notifications import publish

    settings, factory, client, headers, other, other_headers, _ = accounts
    slug = f"test-{uuid4().hex}"
    company = f"测试企业-{slug}"
    now = datetime.now(UTC)

    def feed(status, offset, description):
        return Feed.model_validate(
            {
                "version": 1,
                "source": {
                    "slug": slug,
                    "name": company,
                    "homepage": "https://careers.example.org/",
                    "listing_hosts": ["careers.example.org"],
                    "approval_reference": "disposable integration fixture",
                },
                "jobs": [
                    {
                        "id": "1",
                        "title": "研发工程师",
                        "company_name": company,
                        "country_code": "CN",
                        "location_text": "深圳",
                        "source_url": "https://careers.example.org/job/1",
                        "recruitment_url": "https://careers.example.org/apply/1",
                        "description": description,
                        "verified_at": now + timedelta(seconds=offset),
                        "status": status,
                    }
                ],
            }
        )

    class Files:
        def put(self, *_):
            return None

    initial = feed("open", 0, "岗位要求：熟悉 Python，负责研发服务与维护。")
    invalid = initial.model_dump()
    invalid["jobs"][0]["recruitment_url"] = "https://unapproved.example.org/apply/1"
    with pytest.raises(ValidationError, match="outside the approved HTTPS hosts"):
        Feed.model_validate(invalid)
    with pytest.raises(ValueError, match="source is not registered"):
        import_feed(factory.kw["bind"], initial, Files(), scheduled=True)
    imported = import_feed(factory.kw["bind"], initial, Files())
    assert imported.status == "succeeded"
    job_id = result(client.get(f"{API}/jobs", params={"q": company}))["items"][0]["id"]
    assert result(client.get(f"{API}/jobs/{job_id}/actions"))["can_subscribe"]
    target = result(
        client.post(f"{API}/subscriptions", headers=headers, json={"target_job_id": job_id}),
        201,
    )
    result(
        client.patch(
            f"{API}/subscriptions/{target['id']}", headers=headers, json={"enabled": False}
        )
    )
    duplicate = result(
        client.post(f"{API}/subscriptions", headers=headers, json={"target_job_id": job_id}),
        201,
    )
    assert duplicate["id"] == target["id"] and duplicate["enabled"]
    application = result(
        client.post(f"{API}/applications", headers=headers, json={"job_id": job_id}), 201
    )
    assert application["recruitment_url"] == "https://careers.example.org/apply/1"
    sub = result(
        client.post(
            f"{API}/subscriptions",
            headers=headers,
            json={"company": company, "city": "深圳", "frequency": "instant"},
        ),
        201,
    )
    second = result(
        client.post(
            f"{API}/subscriptions", headers=headers, json={"company": company, "frequency": "daily"}
        ),
        201,
    )
    delayed = result(
        other.post(
            f"{API}/subscriptions",
            headers=other_headers,
            json={"company": company, "skill": "K8s", "frequency": "daily"},
        ),
        201,
    )
    assert delayed["skill"] == "Kubernetes"
    assert (
        other.delete(f"{API}/subscriptions/{sub['id']}", headers=other_headers).status_code == 404
    )
    description = "岗位要求：熟悉 Python、Redis 和 Kubernetes，负责研发服务与维护。"
    changed = feed("open", 1, description)
    assert import_feed(factory.kw["bind"], changed, Files(), scheduled=True) is None
    assert import_feed(factory.kw["bind"], changed, Files()).changed_count == 1
    with factory() as db:
        publish(db)
        publish(db)
    inbox = result(client.get(f"{API}/notifications"))
    assert len(inbox["items"]) == inbox["unread_count"] == 1
    notice = inbox["items"][0]
    assert notice["source_url"] == "https://careers.example.org/job/1"
    assert notice["change_type"] == "updated" and notice["snapshot_id"]
    assert result(other.get(f"{API}/notifications"))["unread_count"] == 0
    with factory.begin() as db:
        daily = db.scalars(
            select(JobNotification).where(JobNotification.subscription_id == UUID(delayed["id"]))
        ).one()
        assert daily.available_at.astimezone(UTC).hour == 1
        assert daily.available_at > datetime.now(UTC)
        daily.available_at = datetime.now(UTC) - timedelta(seconds=1)
    assert result(other.get(f"{API}/notifications"))["unread_count"] == 1
    assert (
        other.patch(
            f"{API}/notifications/{notice['id']}", headers=other_headers, json={"read": True}
        ).status_code
        == 404
    )
    result(
        client.patch(f"{API}/notifications/{notice['id']}", headers=headers, json={"read": True})
    )
    assert result(client.get(f"{API}/notifications"))["unread_count"] == 0

    path = tmp_path / "approved-feed.json"
    path.write_text(feed("suspected_removed", 2, description).model_dump_json(), encoding="utf-8")
    settings = settings.model_copy(update={"job_feed_file": str(path)})
    with factory.begin() as db:
        db.execute(
            update(JobSource)
            .where(JobSource.id == imported.source_id)
            .values(last_attempt_at=now - timedelta(hours=2))
        )

    async def process_scheduled_change():
        if not settings.redis_url:
            await refresh_approved_feed({"settings": settings, "engine": factory.kw["bind"]})
            return
        scheduler = asyncio.create_task(run("scheduler", settings))
        worker = asyncio.create_task(run("ingestion-worker", settings))
        try:
            async with asyncio.timeout(10):
                while True:
                    items = result(client.get(f"{API}/notifications"))["items"]
                    if items[0]["change_type"] == "removed_suspected":
                        return
                    await asyncio.sleep(0.2)
        finally:
            scheduler.cancel()
            worker.cancel()
            await asyncio.gather(scheduler, worker, return_exceptions=True)

    run_async(process_scheduled_change())
    with factory() as db:
        publish(db)
    assert (
        result(client.get(f"{API}/notifications"))["items"][0]["change_type"] == "removed_suspected"
    )
    assert (
        result(client.get(f"{API}/notifications", params={"limit": 1, "offset": 1}))["items"][0][
            "id"
        ]
        == notice["id"]
    )
    for identifier in (sub["id"], second["id"], target["id"]):
        result(client.delete(f"{API}/subscriptions/{identifier}", headers=headers))
    assert (
        import_feed(
            factory.kw["bind"],
            feed("closed", 3, description),
            Files(),
        ).changed_count
        == 1
    )
    with factory() as db:
        publish(db)
    assert len(result(client.get(f"{API}/notifications"))["items"]) == 2
    assert result(client.get(f"{API}/applications/{application['id']}"))["recruitment_url"] is None
