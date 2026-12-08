import json
from datetime import UTC, datetime
from uuid import UUID

import pytest
from pydantic import ValidationError
from sqlalchemy import select
from test_jobs import JD, jobs  # noqa: F401

from app.api.job_contracts import ImportJob
from app.db.jobs import Job, JobSnapshot
from app.domain.recruitment import RecruitmentContext
from app.import_official_jobs import CapturedFeed, main
from app.services.jobs import import_job

API = "/api/v1"


def test_expanded_mapping_version_is_accepted_but_unknown_versions_are_rejected():
    now = datetime.now(UTC).isoformat()
    entry = {
        "text": JD,
        "observed_at": now,
        "recruitment_context": {
            "category": "campus",
            "evidence": "官方2027届应届项目",
            "mapping_version": "campus-v2",
        },
    }
    feed = CapturedFeed.model_validate({"collected_at": now, "jobs": [entry]})
    assert feed.jobs[0].recruitment_context.mapping_version == "campus-v2"
    entry["recruitment_context"]["mapping_version"] = "unknown"
    with pytest.raises(ValidationError):
        CapturedFeed.model_validate({"collected_at": now, "jobs": [entry]})


def test_campus_categories_filter_exactly_and_saved_search_preserves_them(jobs):  # noqa: F811
    first, a, _, _, _ = jobs
    for label in ("应届生正式岗", "日常实习", "转正实习"):
        response = first.post(
            API + "/job-imports",
            headers=a,
            json={
                "text": (
                    f"岗位名称：{label}后端开发工程师\n招聘类型：{label}\n"
                    "岗位职责\n研发 Python 服务\n任职要求\n熟悉 Python"
                ),
            },
        )
        assert response.status_code == 201
    for category in ("campus", "daily_internship", "conversion_internship"):
        response = first.get(
            API + "/jobs", headers=a, params={"view": "all", "recruitment_category": category}
        )
        assert response.status_code == 200
        data = response.json()["data"]
        assert data["total"] == 1
        assert data["items"][0]["employment_type"] == category
    assert (
        first.get(API + "/jobs", params={"recruitment_category": "experienced"}).status_code == 422
    )
    response = first.post(
        API + "/saved-searches",
        headers=a,
        json={"name": "转正实习", "filters": {"recruitment_category": "conversion_internship"}},
    )
    assert response.status_code in {200, 201}
    assert (
        first.get(API + "/saved-searches", headers=a).json()["data"]["items"][0]["filters"][
            "recruitment_category"
        ]
        == "conversion_internship"
    )


def test_retired_jobs_do_not_reappear_through_status_filter_and_applications_remain(jobs):  # noqa: F811
    first, a, _, _, _ = jobs
    row = first.post(API + "/job-imports", headers=a, json={"text": JD}).json()["data"]
    application = first.post(
        API + "/applications", headers=a, json={"job_id": row["id"], "notes": "保留历史投递"}
    )
    assert application.status_code == 201
    with first.app.state.session_factory.begin() as db:
        retired = db.get(Job, row["id"])
        retired.is_listed = False
        retired.salary_min, retired.salary_max = 100, 200
        retired.salary_currency, retired.salary_period = "CNY", "day"
    data = first.get(
        API + "/jobs", headers=a, params={"view": "all", "verification_status": "unverified"}
    ).json()["data"]
    assert data["total"] == 0
    from app.services.recommendations import context

    with first.app.state.session_factory() as db:
        _, peers = context(db, UUID(first.get(API + "/me").json()["data"]["id"]))
        assert peers == {}
    assert (
        first.get(API + "/applications/" + application.json()["data"]["id"], headers=a).json()[
            "data"
        ]["notes"]
        == "保留历史投递"
    )


def test_official_category_is_snapshot_metadata_and_untrusted_import_cannot_set_it(jobs):  # noqa: F811
    first, a, _, _, _ = jobs
    owner = UUID(first.get(API + "/me").json()["data"]["id"])
    context = RecruitmentContext(
        category="conversion_internship", evidence="官网招聘项目：校园招聘 / 转正实习；岗位 ID 123"
    )
    with first.app.state.session_factory() as db:
        row = import_job(
            db,
            first.app.state.settings,
            owner,
            ImportJob(text=JD),
            official=True,
            recruitment_context=context,
        )
    assert row.employment_type == "conversion_internship"
    assert any(
        e.field_name == "employment_type" and e.extraction_method == "source_metadata"
        for e in row.evidence
    )
    with first.app.state.session_factory() as db:
        snapshot = db.scalar(select(JobSnapshot).where(JobSnapshot.id == row.current_snapshot_id))
        assert snapshot.fetch_metadata["recruitment_context"] == context.model_dump()
    response = first.post(
        API + "/job-imports",
        headers=a,
        json={"text": JD, "recruitment_context": context.model_dump()},
    )
    assert response.status_code == 422


def test_official_cli_rejects_uncategorized_batch_before_any_write(tmp_path, monkeypatch):
    path = tmp_path / "feed.json"
    path.write_text(
        json.dumps(
            {
                "collected_at": datetime.now(UTC).isoformat(),
                "jobs": [
                    {"text": JD, "observed_at": datetime.now(UTC).isoformat()},
                ],
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr("sys.argv", ["official_import", str(path), "--owner", "admin@example.com"])
    with pytest.raises(SystemExit, match="source-backed"):
        main()


def test_category_evidence_creates_immutable_snapshot_even_when_jd_and_type_are_unchanged(jobs):  # noqa: F811
    first, _, _, _, _ = jobs
    owner = UUID(first.get(API + "/me").json()["data"]["id"])
    payload = ImportJob(
        text="岗位名称：2027校招后端开发工程师\n岗位职责\n开发Python服务\n任职要求\n本科应届生"
    )
    context = RecruitmentContext(category="campus", evidence="官网校园招聘项目：2027届应届生")
    with first.app.state.session_factory() as db:
        old = import_job(db, first.app.state.settings, owner, payload, official=True)
    assert old.employment_type == "campus"
    with first.app.state.session_factory() as db:
        current = import_job(
            db, first.app.state.settings, owner, payload, official=True, recruitment_context=context
        )
    assert current.current_snapshot_id != old.current_snapshot_id
    with first.app.state.session_factory() as db:
        assert (
            "recruitment_context" not in db.get(JobSnapshot, old.current_snapshot_id).fetch_metadata
        )
    with first.app.state.session_factory() as db:
        repeated = import_job(
            db, first.app.state.settings, owner, payload, official=True, recruitment_context=context
        )
    assert repeated.current_snapshot_id == current.current_snapshot_id
