from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.api.admin_contracts import (
    FeedbackReview,
    JobCorrection,
    JobReview,
    OpsDashboard,
    ResourceReview,
    ReviewedEvidence,
    SourceItem,
    UserFeedbackInput,
)
from app.db.admin import AdminAudit, DeletionRequest, ProductEvent, UserFeedback
from app.db.jobs import Job, JobEvidence, JobSource, SourceSyncRun
from app.db.learning import LearningResource
from app.db.research import ResearchRun
from app.domain.accounts import AccountError
from app.domain.jobs import JobRecord, safe_display_url, searchable
from app.repositories import jobs
from app.services.job_records import JOB_FIELDS, save_job_record


def audit(
    db: Session,
    actor: UUID,
    request_id: str,
    action: str,
    target_type: str,
    target: UUID,
    reason: str,
    before: dict,
    after: dict,
) -> None:
    db.add(
        AdminAudit(
            actor_user_id=actor,
            request_id=request_id,
            action=action,
            target_type=target_type,
            target_id=target,
            reason=reason,
            before_summary=before,
            after_summary=after,
        )
    )


def file_feedback(db: Session, owner: UUID, body: UserFeedbackInput) -> UserFeedback:
    if body.target_type == "job" and not db.scalar(
        jobs.visible_jobs(None, "public").where(Job.id == body.target_id)
    ):
        raise AccountError(404, "JOB_NOT_FOUND", "找不到可反馈的公开岗位。")
    if body.target_type == "resource" and not db.scalar(
        select(LearningResource.id).where(
            LearningResource.id == body.target_id, LearningResource.review_status == "approved"
        )
    ):
        raise AccountError(404, "RESOURCE_NOT_FOUND", "找不到可反馈的学习资源。")
    item = UserFeedback(user_id=owner, **body.model_dump())
    db.add(item)
    db.flush()
    return item


def feedback(db: Session, owner: UUID | None, offset: int) -> list[UserFeedback]:
    query = select(UserFeedback)
    if owner is not None:
        query = query.where(UserFeedback.user_id == owner)
    return list(
        db.scalars(
            query.order_by(UserFeedback.created_at.desc(), UserFeedback.id).offset(offset).limit(40)
        )
    )


def review_feedback(
    db: Session, actor: UUID, request_id: str, target: UUID, body: FeedbackReview
) -> UserFeedback:
    item = db.get(UserFeedback, target, with_for_update=True)
    if not item:
        raise AccountError(404, "FEEDBACK_NOT_FOUND", "找不到该反馈。")
    if item.status in {"resolved", "rejected"}:
        raise AccountError(409, "FEEDBACK_ALREADY_CLOSED", "该反馈已经结案。")
    audit(
        db,
        actor,
        request_id,
        "feedback.review",
        "feedback",
        target,
        body.reason,
        {"status": item.status},
        {"status": body.status},
    )
    item.status = body.status
    item.handled_by = actor
    item.handled_at = datetime.now(UTC)
    item.resolution_note = body.reason
    return item


def _source_item(source: JobSource, run: SourceSyncRun | None) -> SourceItem:
    return SourceItem(
        id=source.id,
        name=source.name,
        base_url=safe_display_url(source.base_url),
        license_status=source.license_status,
        enabled=source.enabled,
        last_success_at=source.last_success_at,
        last_attempt_at=source.last_attempt_at,
        latest_status=run.status if run else None,
        latest_error=run.error_code if run else None,
    )


def sources(db: Session) -> list[SourceItem]:
    latest = (
        select(SourceSyncRun.id)
        .where(SourceSyncRun.source_id == JobSource.id)
        .order_by(SourceSyncRun.started_at.desc(), SourceSyncRun.id)
        .limit(1)
        .correlate(JobSource)
        .scalar_subquery()
    )
    return [
        _source_item(source, run)
        for source, run in db.execute(
            select(JobSource, SourceSyncRun)
            .outerjoin(SourceSyncRun, SourceSyncRun.id == latest)
            .order_by(JobSource.name, JobSource.id)
        )
    ]


def set_source(
    db: Session, actor: UUID, request_id: str, target: UUID, enabled: bool, reason: str
) -> SourceItem:
    row = db.get(JobSource, target, with_for_update=True)
    if not row:
        raise AccountError(404, "SOURCE_NOT_FOUND", "找不到该数据源。")
    if enabled and (row.license_status != "approved" or row.market != "CN"):
        raise AccountError(409, "SOURCE_NOT_APPROVED", "启用前需要已批准的国内招聘来源。")
    audit(
        db,
        actor,
        request_id,
        "source.set_enabled",
        "source",
        target,
        reason,
        {"enabled": row.enabled},
        {"enabled": enabled},
    )
    row.enabled = enabled
    latest = db.scalar(
        select(SourceSyncRun)
        .where(SourceSyncRun.source_id == target)
        .order_by(SourceSyncRun.started_at.desc(), SourceSyncRun.id)
        .limit(1)
    )
    return _source_item(row, latest)


def _job_query():
    return select(Job).where(
        Job.visibility == "public", Job.country_code == "CN", Job.current_snapshot_id.is_not(None)
    )


def _job_item(job: Job, evidence: list[ReviewedEvidence] | None = None) -> JobReview:
    return JobReview(
        id=job.id,
        title=job.title,
        company=job.company_name,
        location=job.location_text,
        snapshot_id=job.current_snapshot_id,
        last_verified_at=job.last_verified_at,
        source_url=safe_display_url(job.source_url),
        hidden=job.moderation_hidden,
        evidence=evidence or [],
    )


def public_jobs(db: Session, query: str, offset: int) -> list[JobReview]:
    statement = _job_query()
    if query.strip():
        value = searchable(query.strip())
        statement = statement.where(
            or_(
                jobs.literal_contains(Job.title, value),
                jobs.literal_contains(Job.company_name, value),
            )
        )
    return [
        _job_item(job)
        for job in db.scalars(
            statement.order_by(Job.updated_at.desc(), Job.id).offset(offset).limit(40)
        )
    ]


def require_public_job(db: Session, target: UUID, *, lock: bool = False) -> Job:
    query = _job_query().where(Job.id == target)
    row = db.scalar(query.with_for_update() if lock else query)
    if not row:
        raise AccountError(404, "JOB_NOT_FOUND", "找不到可审核的公开岗位。")
    return row


def job_review(db: Session, target: UUID) -> JobReview:
    job = require_public_job(db, target)
    evidence = db.scalars(
        select(JobEvidence)
        .where(JobEvidence.job_id == job.id, JobEvidence.snapshot_id == job.current_snapshot_id)
        .order_by(JobEvidence.field_name, JobEvidence.id)
    )
    return _job_item(job, [ReviewedEvidence.model_validate(item) for item in evidence])


def correct_job(
    db: Session, actor: UUID, request_id: str, target: UUID, body: JobCorrection
) -> JobReview:
    job = require_public_job(db, target, lock=True)
    if job.current_snapshot_id != body.expected_snapshot_id:
        raise AccountError(409, "JOB_VERSION_CONFLICT", "岗位来源已更新，请重新审核。")
    prior = jobs.get_snapshot(db, job.id, body.expected_snapshot_id)
    assert prior is not None
    decisions = {}
    if body.evidence_reviews:
        lines = list(
            db.scalars(
                select(JobEvidence)
                .where(
                    JobEvidence.snapshot_id == prior.id,
                    JobEvidence.job_id == job.id,
                    JobEvidence.id.in_(body.evidence_reviews),
                )
                .with_for_update()
            )
        )
        if len(lines) != len(body.evidence_reviews):
            raise AccountError(422, "INVALID_EVIDENCE_REVIEW", "请选择当前岗位版本的字段证据。")
        for line in lines:
            before_status = line.review_status
            line.review_status = body.evidence_reviews[line.id]
            decisions[str(line.id)] = {"before": before_status, "after": line.review_status}
    fields = {
        name: value
        for name, value in {"title": body.title, "location_text": body.location}.items()
        if value is not None and getattr(job, name) != value
    }
    before = {"snapshot_id": str(prior.id), "hidden": job.moderation_hidden}
    if fields:
        original_id = prior.fetch_metadata.get("original_snapshot_id", str(prior.id))
        reviewed = frozenset(prior.fetch_metadata.get("reviewed_fields", ())) | fields.keys()
        payload = {name: getattr(job, name) for name in JOB_FIELDS}
        record = JobRecord(
            description=prior.extracted_fields["description"],
            requirements=tuple(prior.extracted_fields["requirements"]),
            responsibilities=tuple(prior.extracted_fields["responsibilities"]),
            skills=tuple(job.skills),
            **(payload | fields),
        )
        save_job_record(
            db,
            job,
            record,
            None,
            datetime.now(UTC),
            raw=b"",
            mime=prior.original_mime_type,
            original=prior,
            reviewed=frozenset(reviewed),
            fetch_metadata={
                "original_snapshot_id": str(original_id),
                "reviewed_fields": sorted(reviewed),
            },
        )
    if body.hidden is not None:
        job.moderation_hidden = body.hidden
    audit(
        db,
        actor,
        request_id,
        "job.review",
        "job",
        target,
        body.reason,
        before,
        {
            "snapshot_id": str(job.current_snapshot_id),
            "hidden": job.moderation_hidden,
            "corrected_fields": sorted(fields),
            "evidence_reviews": decisions,
        },
    )
    db.flush()
    return job_review(db, target)


def update_resource(
    db: Session, actor: UUID, request_id: str, target: UUID, body: ResourceReview
) -> LearningResource:
    row = db.get(LearningResource, target, with_for_update=True)
    if not row:
        raise AccountError(404, "RESOURCE_NOT_FOUND", "找不到该学习资源。")
    if body.url is not None:
        url = safe_display_url(body.url, keep_fragment=True)
        if not url or not url.startswith("https://"):
            raise AccountError(
                422, "INVALID_RESOURCE_URL", "学习资源必须使用可公开访问的 HTTPS 链接。"
            )
        if db.scalar(
            select(LearningResource.id).where(
                LearningResource.url == url, LearningResource.id != target
            )
        ):
            raise AccountError(409, "RESOURCE_URL_CONFLICT", "已有相同链接的学习资源。")
        row.url = url
    audit(
        db,
        actor,
        request_id,
        "resource.review",
        "resource",
        target,
        body.reason,
        {"status": row.review_status},
        {"status": body.status, "url_changed": body.url is not None},
    )
    row.review_status = body.status
    row.last_checked_at = datetime.now(UTC)
    if body.title is not None:
        row.title = body.title
    return row


def count_event(db: Session, event: str) -> None:
    statement = insert(ProductEvent).values(
        day=datetime.now(UTC).date(), event_version=1, event_name=event, count=1
    )
    db.execute(
        statement.on_conflict_do_update(
            index_elements=[ProductEvent.day, ProductEvent.event_version, ProductEvent.event_name],
            set_={"count": ProductEvent.count + 1},
        )
    )


def dashboard(db: Session) -> OpsDashboard:
    now = datetime.now(UTC)
    cutoff = now - timedelta(days=30)
    failures = {
        code or "UNKNOWN": count
        for code, count in db.execute(
            select(ResearchRun.error_code, func.count())
            .where(
                ResearchRun.status.in_(("failed", "budget_exceeded")),
                ResearchRun.created_at >= cutoff,
            )
            .group_by(ResearchRun.error_code)
        )
    }
    queued = (
        db.scalar(
            select(func.count())
            .select_from(ResearchRun)
            .where(ResearchRun.status.in_(("queued", "recovery_pending")))
        )
        or 0
    )
    alerts = []
    if db.scalar(
        select(ResearchRun.id)
        .where(ResearchRun.status == "queued", ResearchRun.created_at < now - timedelta(minutes=5))
        .limit(1)
    ):
        alerts.append("RESEARCH_QUEUE_DELAYED")
    if any(row.enabled and row.latest_status in {"failed", "partial"} for row in sources(db)):
        alerts.append("SOURCE_SYNC_FAILED")
    if db.scalar(select(DeletionRequest.id).where(DeletionRequest.status == "retrying").limit(1)):
        alerts.append("ACCOUNT_CLEANUP_RETRYING")
    events = db.execute(
        select(
            ProductEvent.day,
            ProductEvent.event_name,
            ProductEvent.event_version,
            ProductEvent.count,
        )
        .where(ProductEvent.day >= cutoff.date())
        .order_by(ProductEvent.day, ProductEvent.event_name)
    )
    return OpsDashboard(
        events=[row._mapping for row in events],
        failures=failures,
        queued_runs=queued,
        alerts=alerts,
    )
