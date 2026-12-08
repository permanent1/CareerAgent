from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.api.job_action_contracts import (
    ApplicationHistory,
    ApplicationItem,
    CreateApplication,
    JobActionState,
    SavedJobItem,
    UpdateApplication,
)
from app.api.research_contracts import SnapshotRef
from app.db.job_actions import Application, ApplicationEvent, JobSubscription, SavedJob
from app.db.jobs import Job
from app.domain.accounts import AccountError
from app.domain.jobs import safe_display_url
from app.repositories import jobs
from app.services import research_materials
from app.services.admin import count_event


def require_job(db: Session, owner: UUID, job_id: UUID) -> Job:
    job = jobs.visible_job(db, job_id, owner)
    if not job:
        raise AccountError(404, "JOB_NOT_FOUND", "找不到该岗位。")
    return job


def action_state(db: Session, owner: UUID, job_id: UUID) -> JobActionState:
    job = require_job(db, owner, job_id)
    app = db.scalar(
        select(Application.id).where(Application.user_id == owner, Application.job_id == job_id)
    )
    sub = db.scalar(
        select(JobSubscription.id).where(
            JobSubscription.user_id == owner,
            JobSubscription.target_job_id == job_id,
            JobSubscription.enabled,
        )
    )
    return JobActionState(
        saved=db.get(SavedJob, (owner, job_id)) is not None,
        can_subscribe=can_subscribe(job),
        application_id=app,
        subscription_id=sub,
    )


def can_subscribe(job: Job) -> bool:
    return job.visibility == "public" and job.last_verified_at is not None


def save(db: Session, owner: UUID, job_id: UUID, value: bool) -> JobActionState:
    if value:
        require_job(db, owner, job_id)
        created = db.scalar(
            insert(SavedJob)
            .values(user_id=owner, job_id=job_id)
            .on_conflict_do_nothing()
            .returning(SavedJob.job_id)
        )
        if created:
            count_event(db, "job_saved")
        return action_state(db, owner, job_id)
    db.execute(delete(SavedJob).where(SavedJob.user_id == owner, SavedJob.job_id == job_id))
    if jobs.visible_job(db, job_id, owner):
        return action_state(db, owner, job_id)
    return JobActionState(saved=False)


def saved_targets(db: Session, owner: UUID, limit: int) -> list[tuple[UUID, UUID, datetime]]:
    visible = jobs.visible_jobs(owner).with_only_columns(Job.id)
    return [
        tuple(row)
        for row in db.execute(
            select(SavedJob.job_id, Job.current_snapshot_id, SavedJob.created_at)
            .join(Job, Job.id == SavedJob.job_id)
            .where(SavedJob.user_id == owner, Job.id.in_(visible))
            .order_by(SavedJob.created_at.desc(), SavedJob.job_id)
            .limit(limit)
        )
    ]


def saved_list(db: Session, owner: UUID, limit: int) -> list[SavedJobItem]:
    rows = saved_targets(db, owner, limit)
    sources = research_materials.sources(
        db,
        owner,
        "all",
        [SnapshotRef(job_id=job, snapshot_id=snapshot) for job, snapshot, _ in rows],
    )
    by_id = {item.job_id: item for item in sources}
    return [
        SavedJobItem(job_id=job, created_at=created, job=by_id[job])
        for job, _, created in rows
        if job in by_id
    ]


def _owned(db: Session, owner: UUID, app_id: UUID, *, lock: bool = False) -> Application:
    query = select(Application).where(Application.id == app_id, Application.user_id == owner)
    row = db.scalar(query.with_for_update() if lock else query)
    if row is None:
        raise AccountError(404, "APPLICATION_NOT_FOUND", "找不到该投递记录。")
    return row


def _render(db: Session, owner: UUID, rows: list[Application]) -> list[ApplicationItem]:
    keys = [row.job_id for row in rows if row.job_id]
    current = (
        {job.id: job for job in db.scalars(jobs.visible_jobs(owner).where(Job.id.in_(keys)))}
        if keys
        else {}
    )
    material = research_materials.sources(
        db,
        owner,
        "all",
        [
            SnapshotRef(job_id=job.id, snapshot_id=job.current_snapshot_id)
            for job in current.values()
        ],
    )
    by_id = {job.job_id: job for job in material}
    now = datetime.now(UTC)
    items = []
    for row in rows:
        item = ApplicationItem.model_validate(row)
        job = current.get(row.job_id)
        item.job = by_id.get(row.job_id)
        if (
            job
            and job.visibility == "public"
            and job.is_listed
            and jobs.verification_label(job, now) == "open_confirmed"
        ):
            item.recruitment_url = safe_display_url(job.recruitment_url)
        items.append(item)
    return items


def list_applications(
    db: Session, owner: UUID, archived: bool, limit: int, offset: int
) -> list[ApplicationItem]:
    return _render(
        db,
        owner,
        list(
            db.scalars(
                select(Application)
                .where(Application.user_id == owner, Application.is_archived.is_(archived))
                .order_by(Application.updated_at.desc(), Application.id)
                .limit(limit)
                .offset(offset)
            )
        ),
    )


def detail(db: Session, owner: UUID, app_id: UUID) -> ApplicationItem:
    row = _owned(db, owner, app_id)
    item = _render(db, owner, [row])[0]
    item.history = [
        ApplicationHistory.model_validate(event)
        for event in db.scalars(
            select(ApplicationEvent)
            .where(ApplicationEvent.application_id == row.id)
            .order_by(ApplicationEvent.seq)
        )
    ]
    return item


def create(db: Session, owner: UUID, body: CreateApplication) -> ApplicationItem:
    if body.job_id:
        require_job(db, owner, body.job_id)
    app_id = db.scalar(
        insert(Application)
        .values(user_id=owner, **body.model_dump())
        .on_conflict_do_nothing()
        .returning(Application.id)
    )
    if not app_id:
        raise AccountError(409, "APPLICATION_ALREADY_EXISTS", "此岗位已有投递记录。")
    db.add(ApplicationEvent(application_id=app_id, seq=1, from_stage=None, to_stage=body.stage))
    db.flush()
    return detail(db, owner, app_id)


def update(db: Session, owner: UUID, app_id: UUID, body: UpdateApplication) -> ApplicationItem:
    row = _owned(db, owner, app_id, lock=True)
    if row.version != body.expected_version:
        raise AccountError(409, "APPLICATION_VERSION_CONFLICT", "投递记录已更新，请重新读取。")
    fields = body.model_dump(exclude_unset=True, exclude={"expected_version", "change_note"})
    if "stage_notes" in fields:
        fields["stage_notes"] = {
            **row.stage_notes,
            **{
                stage: {**row.stage_notes.get(stage, {}), **notes}
                for stage, notes in fields["stage_notes"].items()
            },
        }
    for key in ("stage", "notes", "is_archived", "manual_company_name", "manual_job_title"):
        if key in fields and fields[key] is None:
            raise AccountError(422, "INVALID_APPLICATION_FIELD", "该字段不能为空。")
    if row.job_id and fields.keys() & {"manual_company_name", "manual_job_title"}:
        raise AccountError(422, "APPLICATION_ORIGIN_IMMUTABLE", "站内岗位不能改成站外记录。")
    if body.stage and body.stage != row.stage:
        seq = db.scalar(
            select(func.max(ApplicationEvent.seq)).where(ApplicationEvent.application_id == row.id)
        )
        db.add(
            ApplicationEvent(
                application_id=row.id,
                seq=(seq or 0) + 1,
                from_stage=row.stage,
                to_stage=body.stage,
                note=body.change_note,
            )
        )
    if fields:
        for key, value in fields.items():
            setattr(row, key, value)
        row.version += 1
        row.updated_at = datetime.now(UTC)
    db.flush()
    return detail(db, owner, app_id)
