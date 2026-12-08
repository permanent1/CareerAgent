from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from datetime import datetime
from uuid import UUID

from sqlalchemy import Engine, case, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.db.jobs import Job, JobChangeEvent, JobSource, SourceSyncRun


@contextmanager
def lock_source(engine: Engine, slug: str) -> Iterator[Session | None]:
    # A connection-level lock survives the transactions that record each successful page.
    key = {"name": f"careeragent:ingestion:{slug}"}
    with engine.connect() as connection:
        acquired = connection.scalar(
            text("SELECT pg_try_advisory_lock(hashtextextended(:name, 0))"), key
        )
        connection.commit()
        if not acquired:
            yield None
            return
        try:
            with Session(bind=connection, expire_on_commit=False) as db:
                yield db
        finally:
            connection.execute(text("SELECT pg_advisory_unlock(hashtextextended(:name, 0))"), key)
            connection.commit()


def get_or_create_source(
    db: Session,
    *,
    slug: str,
    name: str,
    base_url: str,
    access_policy: dict[str, object],
    poll_interval_seconds: int,
    source_type: str = "public_api",
    market: str | None = None,
) -> JobSource:
    db.execute(
        insert(JobSource)
        .values(
            slug=slug,
            name=name,
            base_url=base_url,
            source_type=source_type,
            market=market,
            access_policy=access_policy,
            license_status="approved",
            enabled=True,
            poll_interval_seconds=poll_interval_seconds,
        )
        .on_conflict_do_nothing(index_elements=[JobSource.slug])
    )
    return db.scalars(select(JobSource).where(JobSource.slug == slug)).one()


def finish_interrupted_runs(db: Session, source_id: UUID, now: datetime) -> None:
    db.execute(
        update(SourceSyncRun)
        .where(SourceSyncRun.source_id == source_id, SourceSyncRun.status == "running")
        .values(
            status=case((SourceSyncRun.changed_count > 0, "partial"), else_="failed"),
            finished_at=now,
            error_code="interrupted",
            error_summary="Source sync ended before completion",
        )
    )


def jobs_for_listings(db: Session, source_id: UUID, remote_ids: Sequence[str]) -> dict[str, Job]:
    return {
        job.source_job_id: job
        for job in db.scalars(
            select(Job).where(
                Job.source_id == source_id,
                Job.visibility == "public",
                Job.source_job_id.in_(remote_ids),
            )
        )
        if job.source_job_id is not None
    }


def jobs_due_for_status(
    db: Session, source_id: UUID, started_at: datetime, limit: int
) -> dict[str, Job]:
    return {
        job.source_job_id: job
        for job in db.scalars(
            select(Job)
            .where(
                Job.source_id == source_id,
                Job.visibility == "public",
                Job.verification_status != "closed_confirmed",
                (Job.last_checked_at.is_(None) | (Job.last_checked_at < started_at)),
            )
            .order_by(Job.last_checked_at.asc().nulls_first(), Job.id)
            .limit(limit)
        )
        if job.source_job_id is not None
    }


def add_status_event(db: Session, event: JobChangeEvent) -> None:
    db.execute(
        insert(JobChangeEvent)
        .values(
            job_id=event.job_id,
            old_snapshot_id=event.old_snapshot_id,
            new_snapshot_id=event.new_snapshot_id,
            change_type=event.change_type,
            change_fingerprint=event.change_fingerprint,
            diff_summary=event.diff_summary,
            detected_at=event.detected_at,
        )
        .on_conflict_do_nothing(constraint="uq_job_change_fingerprint")
    )
