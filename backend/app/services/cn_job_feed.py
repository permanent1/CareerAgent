from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from typing import Annotated, Literal, Self
from urllib.parse import urlsplit
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints, model_validator
from sqlalchemy import Engine, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.db.jobs import Job, JobChangeEvent, JobSource, SourceSyncRun
from app.domain.accounts import AccountError
from app.domain.jobs import parse_job, safe_display_url
from app.repositories import job_sync as repository
from app.services.job_records import SnapshotFiles, save_job_record

type ShortText = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)
]
type URLText = Annotated[str, StringConstraints(max_length=2048)]
type Host = Annotated[
    str,
    StringConstraints(to_lower=True, pattern=r"^[a-z0-9][a-z0-9.-]*\.[a-z]{2,63}$", max_length=253),
]
MAX_FEED_BYTES = 16 * 1024 * 1024


def load_feed(path: Path) -> Feed:
    with path.open("rb") as stream:
        raw = stream.read(MAX_FEED_BYTES + 1)
    if len(raw) > MAX_FEED_BYTES:
        raise ValueError("Feed exceeds size limit")
    return Feed.model_validate_json(raw)


class FeedModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class FeedSource(FeedModel):
    slug: Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9-]{2,62}$")]
    name: ShortText
    homepage: URLText
    listing_hosts: Annotated[list[Host], Field(min_length=1, max_length=50)]
    approval_reference: ShortText
    embedding_allowed: bool = False


class FeedJob(FeedModel):
    id: ShortText
    title: ShortText
    company_name: ShortText
    country_code: Annotated[str, StringConstraints(pattern=r"^[A-Z]{2}$")]
    location_text: ShortText
    source_url: URLText
    recruitment_url: URLText | None = None
    description: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=10, max_length=60_000)
    ]
    job_category: (
        Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)] | None
    ) = None
    employment_type: (
        Literal["internship", "campus", "experienced", "full_time", "part_time", "contract"] | None
    ) = None
    posted_at: AwareDatetime | None = None
    deadline_at: AwareDatetime | None = None
    verified_at: AwareDatetime
    status: Literal["open", "closed", "suspected_removed"]


def _approved_url(value: str, hosts: frozenset[str]) -> str:
    url = safe_display_url(value)
    parts = urlsplit(url or "")
    if (
        not url
        or parts.scheme != "https"
        or parts.hostname not in hosts
        or parts.port not in {443, None}
    ):
        raise ValueError("The job URL is outside the approved HTTPS hosts")
    return url


class Feed(FeedModel):
    version: Literal[1]
    source: FeedSource
    jobs: Annotated[list[FeedJob], Field(max_length=1000)]

    @model_validator(mode="after")
    def verify_provenance(self) -> Self:
        homepage = safe_display_url(self.source.homepage)
        if not homepage or not homepage.startswith("https://"):
            raise ValueError("Source homepage must use HTTPS")
        self.source.homepage = homepage
        if self.source.slug == "jobicy":
            raise ValueError("The retired international source cannot be reused")
        hosts = frozenset(self.source.listing_hosts)
        ids: set[str] = set()
        limit = datetime.now(UTC) + timedelta(minutes=5)
        for job in self.jobs:
            if job.id in ids:
                raise ValueError("Duplicate listing ID in feed")
            ids.add(job.id)
            if job.country_code != "CN":
                continue
            if job.verified_at > limit:
                raise ValueError("The verification time is in the future")
            job.source_url = _approved_url(job.source_url, hosts)
            if job.recruitment_url is not None:
                job.recruitment_url = _approved_url(job.recruitment_url, hosts)
        return self


@dataclass(frozen=True, slots=True)
class ImportResult:
    source_id: UUID
    run_id: UUID
    status: str
    fetched_count: int
    changed_count: int
    skipped_non_cn: int
    error_code: str | None


def _record_listing(
    db: Session, run: SourceSyncRun, item: FeedJob, job: Job | None, files: SnapshotFiles
) -> bool:
    if (
        job is not None
        and job.last_verified_at is not None
        and item.verified_at < job.last_verified_at
    ):
        return False
    status = {
        "open": "open_confirmed",
        "closed": "closed_confirmed",
        "suspected_removed": "suspected_removed",
    }[item.status]
    if item.status == "suspected_removed" and (
        job is None or job.verification_status == "closed_confirmed"
    ):
        return False
    previous_status = job.verification_status if job else None
    old_snapshot_id = job.current_snapshot_id if job else None
    if job is None:
        job = Job(
            source_id=run.source_id,
            source_job_id=item.id,
            visibility="public",
            title=item.title,
            first_seen_at=run.started_at,
            country_code="CN",
        )
        db.add(job)
    job.country_code = "CN"
    job.last_checked_at = run.started_at
    if item.status != "suspected_removed":
        job.last_verified_at = item.verified_at
    job.verification_status = status
    job.is_listed = item.status == "open"
    db.flush()
    record = parse_job(
        item.description,
        title=item.title,
        company_name=item.company_name,
        location_text=item.location_text,
        source_url=item.source_url,
        recruitment_url=item.recruitment_url,
        employment_type=item.employment_type,
        job_category=item.job_category,
        posted_at=item.posted_at.astimezone(UTC) if item.posted_at else None,
        deadline_at=item.deadline_at.astimezone(UTC) if item.deadline_at else None,
    )
    changed = save_job_record(
        db,
        job,
        record,
        files,
        run.started_at,
        raw=item.model_dump_json().encode(),
        mime="application/json",
        fetch_metadata={"connector_mapping_version": "cn-authorized-feed-v1"},
    )
    if previous_status and previous_status != status:
        db.add(
            JobChangeEvent(
                job_id=job.id,
                old_snapshot_id=old_snapshot_id,
                new_snapshot_id=job.current_snapshot_id,
                change_type={
                    "open": "reopened",
                    "closed": "closed_confirmed",
                    "suspected_removed": "removed_suspected",
                }[item.status],
                change_fingerprint=sha256(f"{status}:{run.id}".encode()).hexdigest(),
                diff_summary={"verification_status": {"before": previous_status, "after": status}},
                detected_at=run.started_at,
            )
        )
    return changed or bool(previous_status and previous_status != status)


def import_feed(
    engine: Engine, feed: Feed, files: SnapshotFiles, *, scheduled: bool = False
) -> ImportResult | None:
    config = feed.source
    items = [job for job in feed.jobs if job.country_code == "CN"]
    timestamp = datetime.now(UTC)
    with repository.lock_source(engine, config.slug) as db:
        if db is None:
            raise ValueError("A feed with this slug is already importing")
        with db.begin():
            if scheduled:
                source = db.scalar(select(JobSource).where(JobSource.slug == config.slug))
                if source is None:
                    raise ValueError("Scheduled feed source is not registered")
            else:
                source = repository.get_or_create_source(
                    db,
                    slug=config.slug,
                    name=config.name,
                    base_url=config.homepage,
                    source_type="authorized_json_feed",
                    market="CN",
                    poll_interval_seconds=3600,
                    access_policy={
                        "approval_reference": config.approval_reference,
                        "listing_hosts": sorted(set(config.listing_hosts)),
                        "public_listing_allowed": True,
                        "storage_allowed": True,
                        "embedding_allowed": config.embedding_allowed,
                    },
                )
            if (
                source.market != "CN"
                or source.source_type != "authorized_json_feed"
                or not source.enabled
                or source.license_status != "approved"
                or source.base_url != config.homepage
                or source.access_policy.get("public_listing_allowed") is not True
                or source.access_policy.get("storage_allowed") is not True
                or source.access_policy.get("approval_reference") != config.approval_reference
                or source.access_policy.get("listing_hosts") != sorted(set(config.listing_hosts))
                or source.access_policy.get("embedding_allowed") is not config.embedding_allowed
            ):
                raise ValueError(
                    "Source is disabled or feed does not match the registered source policy"
                )
            if (
                scheduled
                and source.last_attempt_at
                and timestamp
                < source.last_attempt_at + timedelta(seconds=source.poll_interval_seconds)
            ):
                return None
            repository.finish_interrupted_runs(db, source.id, timestamp)
            run = SourceSyncRun(
                source_id=source.id, started_at=timestamp, fetched_count=len(feed.jobs)
            )
            source.last_attempt_at = timestamp
            db.add(run)
        error_code = _save_listings(db, run, items, files)
        with db.begin():
            run.finished_at = datetime.now(UTC)
            run.status = "failed" if error_code else "succeeded"
            run.error_code = error_code
            if error_code is None:
                source.last_success_at = run.finished_at
        return ImportResult(
            source.id,
            run.id,
            run.status,
            run.fetched_count,
            run.changed_count,
            len(feed.jobs) - len(items),
            error_code,
        )


def _save_listings(
    db: Session, run: SourceSyncRun, items: list[FeedJob], files: SnapshotFiles
) -> str | None:
    try:
        with db.begin():
            previous = repository.jobs_for_listings(db, run.source_id, [item.id for item in items])
            for item in items:
                run.changed_count += int(
                    _record_listing(db, run, item, previous.get(item.id), files)
                )
    except AccountError as exc:
        return exc.code
    except SQLAlchemyError:
        return "database_write_failed"
    return None
