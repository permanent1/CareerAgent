from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from uuid import UUID

from sqlalchemy import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.db.jobs import Job, JobChangeEvent, JobSource, SourceSyncRun
from app.domain.accounts import AccountError
from app.integrations.jobicy import (
    INDUSTRY,
    JOBICY_DOCS,
    JOBICY_ORIGIN,
    MAPPING_VERSION,
    MAX_PAGES,
    MIN_POLL_INTERVAL_SECONDS,
    PAGE_SIZE,
    STATUS_BATCH_SIZE,
    FeedPage,
    JobicyConnector,
    JobicyError,
)
from app.repositories import job_sync as repository
from app.services.job_records import SnapshotFiles, save_job_record

SOURCE_SLUG = "jobicy"
SOURCE_POLICY = {
    "terms_url": f"{JOBICY_DOCS}#fair-use",
    "attribution": "Jobicy",
    "attribution_link": "listing_url",
    "storage_allowed": True,
    "embedding_allowed": True,
    "public_listing_allowed": True,
    "mapping_version": MAPPING_VERSION,
    "industry": INDUSTRY,
    "max_requests_per_second": 1,
    "min_poll_interval_seconds": MIN_POLL_INTERVAL_SECONDS,
    "max_pages": MAX_PAGES,
    "page_size": PAGE_SIZE,
    "status_batch_size": STATUS_BATCH_SIZE,
}


@dataclass(frozen=True, slots=True)
class SyncResult:
    status: str
    run_id: UUID | None = None
    fetched_count: int = 0
    changed_count: int = 0
    error_code: str | None = None
    next_attempt_at: datetime | None = None


def _now() -> datetime:
    return datetime.now(UTC)


def _record_verification(
    db: Session, job: Job, status: str, checked_at: datetime, *, previously_seen: bool = True
) -> bool:
    previous = job.verification_status
    job.last_checked_at = checked_at
    if status != "suspected_removed":
        job.last_verified_at = checked_at
    job.verification_status = status
    job.is_listed = status == "open_confirmed"
    if previous == status or not previously_seen:
        return False

    change_type = {
        "open_confirmed": "reopened",
        "closed_confirmed": "closed_confirmed",
        "suspected_removed": "removed_suspected",
    }[status]
    repository.add_status_event(
        db,
        JobChangeEvent(
            job_id=job.id,
            old_snapshot_id=job.current_snapshot_id,
            new_snapshot_id=job.current_snapshot_id,
            change_type=change_type,
            change_fingerprint=sha256(
                f"{previous}:{status}:{checked_at.isoformat()}".encode()
            ).hexdigest(),
            diff_summary={"verification_status": {"before": previous, "after": status}},
            detected_at=checked_at,
        ),
    )
    return True


def _save_page(
    db: Session,
    run: SourceSyncRun,
    page: FeedPage,
    snapshots: SnapshotFiles,
    seen_ids: set[str],
    checked_at: datetime,
) -> tuple[int, JobicyError | None]:
    saved_count = 0
    failure = None
    with db.begin():
        run.fetched_count += len(page.listings) + page.rejected_count
        existing = repository.jobs_for_listings(
            db, run.source_id, [listing.source_job_id for listing in page.listings]
        )
        for listing in page.listings:
            if listing.source_job_id in seen_ids:
                continue
            seen_ids.add(listing.source_job_id)
            try:
                with db.begin_nested():
                    job = existing.get(listing.source_job_id)
                    previously_seen = job is not None
                    if job is None:
                        job = Job(
                            source_id=run.source_id,
                            source_job_id=listing.source_job_id,
                            visibility="public",
                            title=listing.record.title,
                            first_seen_at=checked_at,
                        )
                        db.add(job)
                    status_changed = _record_verification(
                        db, job, "open_confirmed", checked_at, previously_seen=previously_seen
                    )
                    db.flush()
                    content_changed = save_job_record(
                        db,
                        job,
                        listing.record,
                        snapshots,
                        checked_at,
                        raw=listing.raw,
                        mime="application/json",
                        fetch_metadata={
                            "connector_mapping_version": MAPPING_VERSION,
                            "endpoint": f"{JOBICY_ORIGIN}/api/jobs",
                            "industry": INDUSTRY,
                        },
                    )
                run.changed_count += int(content_changed or status_changed)
                saved_count += 1
            except AccountError as error:
                if error.code != "JOB_SNAPSHOT_UNAVAILABLE":
                    raise
                failure = JobicyError(
                    "snapshot_write_failed", "Jobicy snapshot could not be stored"
                )
                break
    return saved_count, failure


def _recheck_unseen_jobs(
    db: Session, run: SourceSyncRun, connector: JobicyConnector, clock: Callable[[], datetime]
) -> int:
    with db.begin():
        due = repository.jobs_due_for_status(db, run.source_id, run.started_at, STATUS_BATCH_SIZE)
    statuses = connector.statuses(list(due))
    checked_at = clock()
    status_map = {
        "active": "open_confirmed",
        "closed": "closed_confirmed",
        "unknown": "suspected_removed",
    }
    with db.begin():
        for source_job_id, status in statuses.items():
            changed = _record_verification(db, due[source_job_id], status_map[status], checked_at)
            run.changed_count += int(changed)
    return len(statuses)


def _execute_run(
    db: Session,
    source: JobSource,
    run: SourceSyncRun,
    connector: JobicyConnector,
    snapshots: SnapshotFiles,
    clock: Callable[[], datetime],
) -> SyncResult:
    rejected = 0
    processed = 0
    seen_ids: set[str] = set()
    problem: JobicyError | None = None
    try:
        for page in connector.pages():
            rejected += page.rejected_count
            count, storage_failure = _save_page(db, run, page, snapshots, seen_ids, clock())
            processed += count
            if storage_failure is not None:
                raise storage_failure
        processed += _recheck_unseen_jobs(db, run, connector, clock)
        if rejected:
            problem = JobicyError(
                "invalid_listings", f"Jobicy returned {rejected} invalid listings"
            )
    except JobicyError as error:
        problem = error
    except SQLAlchemyError:
        problem = JobicyError("database_write_failed", "Jobicy sync database operation failed")

    finished_at = clock()
    with db.begin():
        run.finished_at = finished_at
        if problem is None:
            run.status = "succeeded"
            source.last_success_at = finished_at
        else:
            run.status = "partial" if processed else "failed"
            run.error_code = problem.code
            run.error_summary = str(problem)
            if problem.retry_after_seconds is not None:
                max_retry = (datetime.max.replace(tzinfo=UTC) - finished_at).days * 86400
                wait = min(problem.retry_after_seconds, max_retry)
                source.next_attempt_at = max(
                    source.next_attempt_at or finished_at,
                    finished_at + timedelta(seconds=wait),
                )
    return SyncResult(
        run.status,
        run.id,
        run.fetched_count,
        run.changed_count,
        run.error_code,
        source.next_attempt_at,
    )


def sync_jobicy(
    engine: Engine,
    connector: JobicyConnector,
    snapshots: SnapshotFiles,
    *,
    clock: Callable[[], datetime] = _now,
) -> SyncResult:
    with repository.lock_source(engine, SOURCE_SLUG) as db:
        if db is None:
            return SyncResult("skipped", error_code="source_busy")
        with db.begin():
            source = repository.get_or_create_source(
                db,
                slug=SOURCE_SLUG,
                name="Jobicy",
                base_url=JOBICY_ORIGIN,
                access_policy=SOURCE_POLICY,
                poll_interval_seconds=MIN_POLL_INTERVAL_SECONDS,
            )
            now = clock()
            repository.finish_interrupted_runs(db, source.id, now)
            if not source.enabled or source.license_status != "approved":
                return SyncResult("skipped", error_code="source_disabled")
            interval = timedelta(
                seconds=max(MIN_POLL_INTERVAL_SECONDS, source.poll_interval_seconds)
            )
            due_at = source.next_attempt_at or now
            if source.last_attempt_at is not None:
                due_at = max(due_at, source.last_attempt_at + interval)
            if due_at > now:
                return SyncResult("skipped", error_code="poll_not_due", next_attempt_at=due_at)
            run = SourceSyncRun(source_id=source.id, started_at=now, status="running")
            source.last_attempt_at = now
            source.next_attempt_at = now + interval
            db.add(run)
        return _execute_run(db, source, run, connector, snapshots, clock)
