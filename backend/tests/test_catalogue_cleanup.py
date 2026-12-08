from datetime import UTC, date, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from test_jobs import JD, jobs  # noqa: F401

from app.db.accounts import User
from app.db.job_actions import Application, SavedJob
from app.db.jobs import Job, JobEvidence, JobSnapshot
from app.db.learning import LearningPlan
from app.db.research import ClaimEvidence, ReportClaim, ResearchReport, ResearchRun
from app.domain.accounts import AccountError
from app.services.catalogue_cleanup import DELETION_NOTICE, purge_unconfirmed_jobs

API = "/api/v1"


def prepare(first, headers, texts):
    rows = [
        first.post(API + "/job-imports", headers=headers, json={"text": value}).json()["data"]
        for value in texts
    ]
    with first.app.state.session_factory.begin() as db:
        owner = db.get(Job, UUID(rows[0]["id"])).owner_user_id
        db.get(User, owner).role = "admin"
        for row in rows:
            job = db.get(Job, UUID(row["id"]))
            job.is_listed, job.shared_with_members, job.member_shared_from_version = False, True, 1
            job.employment_type = None
    return owner, [
        dict(
            id=row["id"],
            snapshot_id=row["current_snapshot_id"],
            title=row["title"],
            source_url=row["source_url"],
            reason="campus_category_unconfirmed",
        )
        for row in rows
    ]


def test_purge_physically_removes_unused_jobs_and_preserves_application_notes(jobs):  # noqa: F811
    first, headers, _, _, storage = jobs
    owner, rows = prepare(first, headers, [JD, JD.replace("后端开发实习生", "前端开发实习生")])
    application = first.post(
        API + "/applications",
        headers=headers,
        json={"job_id": rows[1]["id"], "notes": "保留我的备注"},
    )
    assert application.status_code == 201
    application_id = UUID(application.json()["data"]["id"])
    with first.app.state.session_factory.begin() as db:
        db.add(SavedJob(user_id=owner, job_id=UUID(rows[1]["id"])))
        result = purge_unconfirmed_jobs(db, owner, rows)
        assert result["deleted_jobs"] == result["history_stubs"] == 1
        assert len(result["objects"]) == 2
        assert {op["key"] for op in result["objects"]} == set(storage)
    with first.app.state.session_factory() as db:
        assert db.get(Job, UUID(rows[0]["id"])) is None
        assert db.get(JobSnapshot, UUID(rows[0]["snapshot_id"])) is None
        snapshot = db.get(JobSnapshot, UUID(rows[1]["snapshot_id"]))
        assert snapshot.fetch_metadata["content_deleted"] is True
        assert snapshot.extracted_fields["description"] == DELETION_NOTICE
        assert JD.strip() not in str(snapshot.extracted_fields)
        assert db.get(Application, application_id).notes == "保留我的备注"
        assert db.get(SavedJob, (owner, UUID(rows[1]["id"])))
    assert (
        first.get(API + "/jobs", headers=headers, params={"view": "all"}).json()["data"]["total"]
        == 0
    )


def test_purge_preserves_json_only_learning_citations(jobs):  # noqa: F811
    first, headers, _, _, _ = jobs
    owner, rows = prepare(first, headers, [JD])
    with first.app.state.session_factory.begin() as db:
        plan = LearningPlan(
            user_id=owner,
            title="已有学习计划",
            weekly_minutes=60,
            target_date=date.today(),
            generation_params={
                "jobs": [{"job_id": rows[0]["id"], "snapshot_id": rows[0]["snapshot_id"]}]
            },
        )
        db.add(plan)
        db.flush()
        plan_id = plan.id
        result = purge_unconfirmed_jobs(db, owner, rows)
        assert result["deleted_jobs"] == 0 and result["history_stubs"] == 1
    with first.app.state.session_factory() as db:
        assert db.get(LearningPlan, plan_id).generation_params["jobs"][0]["job_id"] == rows[0]["id"]


def test_purge_preserves_report_and_only_its_referenced_evidence(jobs):  # noqa: F811
    first, headers, _, _, _ = jobs
    owner, rows = prepare(first, headers, [JD])
    with first.app.state.session_factory.begin() as db:
        now, run_id, report_id, claim_id = datetime.now(UTC), uuid4(), uuid4(), uuid4()
        evidence = db.scalar(select(JobEvidence).where(JobEvidence.job_id == UUID(rows[0]["id"])))
        evidence_id, quote = evidence.id, evidence.source_excerpt
        db.add(
            ResearchRun(
                id=run_id,
                user_id=owner,
                workflow="research",
                graph_version="test",
                request_id="test",
                status="succeeded",
                deadline_at=now + timedelta(hours=1),
            )
        )
        db.flush()
        db.add(
            ResearchReport(
                id=report_id,
                run_id=run_id,
                user_id=owner,
                title="历史报告",
                summary="已有结论",
                report_body={"source": {"evidence_id": str(evidence_id), "quote": quote}},
                snapshot_ids=[rows[0]["snapshot_id"]],
                prompt_version="test",
                graph_version="test",
            )
        )
        db.flush()
        db.add(
            ReportClaim(
                id=claim_id,
                report_id=report_id,
                claim_key="one",
                claim_text="已有结论",
                claim_kind="fact",
                validation_status="verified",
            )
        )
        db.flush()
        db.add(ClaimEvidence(claim_id=claim_id, evidence_id=evidence_id, relation_type="supports"))
        db.flush()
        result = purge_unconfirmed_jobs(db, owner, rows)
        assert result["preserved_evidence"] == 1
    with first.app.state.session_factory() as db:
        assert db.get(ClaimEvidence, (claim_id, evidence_id))
        assert db.get(JobEvidence, evidence_id).source_excerpt == quote
        assert db.get(ResearchReport, report_id).report_body["source"]["quote"] == quote
        assert (
            len(
                list(
                    db.scalars(select(JobEvidence).where(JobEvidence.job_id == UUID(rows[0]["id"])))
                )
            )
            == 1
        )


def test_purge_rejects_stale_review_whole_batch_and_non_admin(jobs):  # noqa: F811
    first, headers, _, _, _ = jobs
    owner, rows = prepare(first, headers, [JD, JD.replace("后端开发实习生", "前端开发实习生")])
    with first.app.state.session_factory.begin() as db:
        db.get(Job, UUID(rows[1]["id"])).employment_type = "campus"
    with first.app.state.session_factory.begin() as db:
        with pytest.raises(ValueError, match="outside"):
            purge_unconfirmed_jobs(db, owner, rows)
        assert db.get(Job, UUID(rows[0]["id"])).current_snapshot_id
        db.get(User, owner).role = "user"
    with first.app.state.session_factory.begin() as db:
        with pytest.raises(AccountError):
            purge_unconfirmed_jobs(db, owner, rows)


def test_reused_raw_object_is_marked_once_when_an_older_snapshot_is_removed(jobs):  # noqa: F811
    first, headers, _, _, _ = jobs
    owner, rows = prepare(first, headers, [JD])
    with first.app.state.session_factory.begin() as db:
        old = db.get(JobSnapshot, UUID(rows[0]["snapshot_id"]))
        old_id, key = old.id, old.object_key
        newer = JobSnapshot(
            job_id=old.job_id,
            version=2,
            content_hash=old.content_hash,
            source_url=old.source_url,
            object_key=key,
            original_mime_type=old.original_mime_type,
            fetched_at=old.fetched_at,
            extracted_fields=old.extracted_fields,
            fetch_metadata={"metadata_only_change": True},
        )
        db.add(newer)
        db.flush()
        db.get(Job, old.job_id).current_snapshot_id = newer.id
        rows[0]["snapshot_id"] = str(newer.id)
        db.add(SavedJob(user_id=owner, job_id=old.job_id))
    with first.app.state.session_factory.begin() as db:
        result = purge_unconfirmed_jobs(db, owner, rows)
        assert result["deleted_snapshots"] == 1 and result["marker_snapshots"] == 1
        assert result["objects"] == [{"key": key, "operation": "marker"}]
    with first.app.state.session_factory() as db:
        assert db.get(JobSnapshot, old_id) is None
