import os
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.db.jobs import Job, JobSource
from app.main import create_app


def sample():
    return {
        "version": 1,
        "source": {
            "slug": "test-" + uuid4().hex,
            "name": "测试企业招聘",
            "homepage": "https://careers.example.com/",
            "listing_hosts": ["careers.example.com"],
            "approval_reference": "test-only clearance",
        },
        "jobs": [
            {
                "id": "cn-123",
                "title": "后端研发工程师",
                "company_name": "测试企业",
                "country_code": "CN",
                "location_text": "深圳",
                "source_url": "https://careers.example.com/jobs/cn-123",
                "description": "岗位职责：\n开发 Python 服务。\n任职要求：\n本科及以上学历。",
                "verified_at": datetime.now(UTC),
                "status": "open",
            }
        ],
    }


def test_feed_rejects_wrong_domain_and_naive_verification_time():
    from app.services.cn_job_feed import Feed

    raw = sample()
    with pytest.raises(ValueError):
        Feed.model_validate(
            {**raw, "jobs": [{**raw["jobs"][0], "source_url": "https://other.example.com/jobs/1"}]}
        )
    with pytest.raises(ValueError):
        Feed.model_validate({**raw, "jobs": [{**raw["jobs"][0], "verified_at": datetime.now()}]})


def test_public_paths_scope_to_chinese_jobs_and_repeat_import_is_safe():
    from app.services.cn_job_feed import Feed, import_feed

    url = os.getenv("CAREERAGENT_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Requires a migrated disposable PostgreSQL database")

    class Storage:
        objects = {}

        def put(self, key, data, mime):
            self.objects[key] = data

    raw = sample()
    domestic = raw["jobs"][0]
    foreign = {**domestic, "id": "jp-123", "country_code": "JP", "location_text": "东京"}
    raw["jobs"].append(foreign)
    feed = Feed.model_validate(raw)
    engine = create_engine(url)
    storage = Storage()
    first = import_feed(engine, feed, storage)
    again = import_feed(engine, feed, storage)
    assert first.changed_count == 1 and first.skipped_non_cn == 1
    assert again.changed_count == 0 and len(storage.objects) == 1

    with Session(engine) as db, db.begin():
        domestic_job = db.scalars(select(Job).where(Job.source_id == first.source_id)).one()
        assert domestic_job.country_code == "CN"
        job_id, snapshot_id = domestic_job.id, domestic_job.current_snapshot_id
    with TestClient(
        create_app(Settings(_env_file=None, app_env="test", database_url=url))
    ) as client:
        detail = f"/api/v1/jobs/{job_id}"
        snapshot = f"{detail}/snapshots/{snapshot_id}"
        assert client.get(detail).status_code == 200
        assert client.get(snapshot).status_code == 200
        with Session(engine) as db, db.begin():
            db.get(Job, job_id).country_code = "US"
        assert client.get(detail).status_code == 404
        assert client.get(detail + "/history").status_code == 404
        assert client.get(snapshot).status_code == 404
        response = client.get("/api/v1/jobs", params={"company": "测试企业", "scope": "public"})
        assert all(item["id"] != str(job_id) for item in response.json()["data"]["items"])
        with Session(engine) as db, db.begin():
            db.get(Job, job_id).country_code = "CN"
            db.get(JobSource, first.source_id).market = None
        assert client.get(detail).status_code == 404

    with Session(engine) as db, db.begin():
        db.get(JobSource, first.source_id).market = "CN"
    old = {
        **domestic,
        "verified_at": domestic["verified_at"] - timedelta(days=1),
        "status": "closed",
    }
    assert (
        import_feed(engine, Feed.model_validate({**raw, "jobs": [old]}), storage).changed_count == 0
    )
    with Session(engine) as db:
        assert db.get(Job, job_id).verification_status == "open_confirmed"
    engine.dispose()
