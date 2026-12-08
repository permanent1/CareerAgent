from datetime import UTC, date, datetime, time, timedelta
from hashlib import sha256
from uuid import UUID

from sqlalchemy import Select, and_, case, func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.db.job_actions import SavedJob
from app.db.jobs import Company, Job, JobImport, JobSnapshot, JobSource, SavedJobSearch
from app.domain.jobs import searchable

STALE_AFTER = timedelta(days=14)


def public_sources() -> Select[tuple[UUID]]:
    return select(JobSource.id).where(
        JobSource.enabled, JobSource.license_status == "approved", JobSource.market == "CN"
    )


def visible_jobs(owner: UUID | None, scope: str = "all") -> Select[tuple[Job]]:
    public = and_(
        Job.visibility == "public",
        Job.country_code == "CN",
        Job.source_id.in_(public_sources()),
        Job.moderation_hidden.is_(False),
    )
    private = and_(Job.visibility == "private", Job.owner_user_id == owner) if owner else False
    members = (
        and_(
            Job.shared_with_members,
            Job.member_shared_from_version.is_not(None),
            Job.is_listed,
            Job.moderation_hidden.is_(False),
        )
        if owner
        else False
    )
    visibility = {"all": or_(public, private, members), "private": private, "public": public}[scope]
    return select(Job).where(Job.current_snapshot_id.is_not(None), visibility)


def visible_job(db: Session, job_id: UUID, owner: UUID | None) -> Job | None:
    return db.scalar(visible_jobs(owner).where(Job.id == job_id))


def campus_company_counts(db: Session, owner: UUID | None, scope: str) -> list[dict]:
    from app.domain.recruitment import CAMPUS_CATEGORIES

    # Catalogue-wide facets do not shrink when one city or company is selected.
    statement = (
        visible_jobs(owner, scope)
        .where(
            Job.is_listed,
            Job.employment_type.in_(CAMPUS_CATEGORIES),
            Job.company_name.is_not(None),
            func.length(func.trim(Job.company_name)) > 0,
        )
        .with_only_columns(Job.company_name, func.count())
        .group_by(Job.company_name)
        .order_by(func.count().desc(), Job.company_name)
    )
    return [{"name": name, "count": count} for name, count in db.execute(statement)]


def saved_job_ids(db: Session, owner: UUID | None, visible_ids: list[UUID]) -> set[UUID]:
    if owner is None or not visible_ids:
        return set()
    return set(
        db.scalars(
            select(SavedJob.job_id).where(
                SavedJob.user_id == owner, SavedJob.job_id.in_(visible_ids)
            )
        )
    )


def verification(now: datetime):
    return case(
        (
            and_(
                Job.verification_status == "open_confirmed",
                or_(Job.last_verified_at < now - STALE_AFTER, Job.deadline_at < now),
            ),
            "stale",
        ),
        else_=Job.verification_status,
    )


def verification_label(job: Job, now: datetime) -> str:
    if job.verification_status == "open_confirmed" and (
        (job.last_verified_at and job.last_verified_at < now - STALE_AFTER)
        or (job.deadline_at and job.deadline_at < now)
    ):
        return "stale"
    return job.verification_status


def literal_contains(column, value: str):
    value = searchable(value).replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return func.lower(column).like(f"%{value}%", escape="\\")


def utc_start(value: date) -> datetime:
    return datetime.combine(value, time(), tzinfo=UTC)


def get_snapshot(db: Session, job_id: UUID, snapshot_id: UUID) -> JobSnapshot | None:
    return db.scalar(
        select(JobSnapshot).where(JobSnapshot.id == snapshot_id, JobSnapshot.job_id == job_id)
    )


def company_id(db: Session, name: str) -> UUID:
    key = " ".join(searchable(name).split())
    db.execute(
        insert(Company)
        .values(canonical_name=key, display_name=name)
        .on_conflict_do_nothing(index_elements=[Company.canonical_name])
    )
    return db.scalars(select(Company.id).where(Company.canonical_name == key)).one()


def lock_import(db: Session, owner: UUID, import_hash: str) -> JobImport | None:
    lock = int.from_bytes(
        sha256(f"{owner}:{import_hash}".encode()).digest()[:8], "big", signed=True
    )
    db.execute(select(func.pg_advisory_xact_lock(lock)))
    return db.scalar(
        select(JobImport).where(JobImport.user_id == owner, JobImport.import_hash == import_hash)
    )


def saved_searches(owner: UUID) -> Select[tuple[SavedJobSearch]]:
    return select(SavedJobSearch).where(SavedJobSearch.user_id == owner)
