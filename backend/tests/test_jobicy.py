import json
import os
from datetime import UTC, datetime, timedelta
from email.message import Message
from io import BytesIO
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import pytest


def listing(job_id: int, **updates):
    return {
        "id": job_id,
        "url": f"https://jobicy.com/jobs/{job_id}-backend-engineer",
        "jobTitle": "Python Backend Engineer",
        "companyName": "Example Company",
        "companyLogo": "https://example.com/logo.png",
        "jobIndustry": ["Software Engineering"],
        "jobType": ["Full-Time"],
        "jobGeo": "Anywhere",
        "jobLevel": "Senior",
        "jobExcerpt": "Build Python applications.",
        "jobDescription": (
            "<p>Build APIs in Python.</p><script>alert(1)</script>"
            "<h2>Requirements</h2><ul><li>SQL &amp; PostgreSQL</li></ul>"
        ),
        "pubDate": "2026-11-20T11:00:00+02:00",
        "salaryMin": 90000,
        "salaryMax": 125000,
        "salaryCurrency": "USD",
        "salaryPeriod": "yearly",
        **updates,
    }


def feed_page(*jobs, cursor=None):
    return {
        "success": True,
        "statusCode": 200,
        "apiVersion": "2.2.22",
        "friendlyNotice": "Please credit Jobicy and link to the source.",
        "documentationUrl": "https://jobicy.com/jobs-rss-feed",
        "jobs": list(jobs),
        "jobCount": len(jobs),
        "nextCursor": cursor,
        "hasMore": cursor is not None,
    }


class Response(BytesIO):
    def __init__(self, payload):
        super().__init__(
            json.dumps(payload).encode() if not isinstance(payload, bytes) else payload
        )
        self.headers = Message()
        self.headers["Content-Type"] = "application/json"


class FeedTransport:
    def __init__(self, *responses):
        self.responses = iter(responses)
        self.requests = []
        self.time = 0.0

    def open(self, request, timeout):
        self.requests.append((urlsplit(request.full_url), self.time))
        response = next(self.responses)
        if isinstance(response, Exception):
            raise response
        return Response(response)

    def sleep(self, seconds):
        self.time += seconds

    def connector(self):
        from app.integrations.jobicy import JobicyConnector

        return JobicyConnector(
            open_request=self.open, monotonic=lambda: self.time, sleep=self.sleep
        )


def test_cursor_uses_fixed_https_origin_and_preserves_filters_and_request_spacing():
    transport = FeedTransport(
        feed_page(listing(11), cursor="data&industry=other"), feed_page(listing(12))
    )
    pages = list(transport.connector().pages())

    assert [[item.source_job_id for item in page.listings] for page in pages] == [["11"], ["12"]]
    assert [(url.scheme, url.netloc, url.path) for url, _ in transport.requests] == [
        ("https", "jobicy.com", "/api/jobs"),
        ("https", "jobicy.com", "/api/jobs"),
    ]
    assert parse_qs(transport.requests[0][0].query) == {
        "count": ["50"],
        "industry": ["engineering"],
    }
    assert parse_qs(transport.requests[1][0].query) == {
        "count": ["50"],
        "industry": ["engineering"],
        "cursor": ["data&industry=other"],
    }
    assert transport.requests[1][1] - transport.requests[0][1] >= 1


def test_each_feed_pass_has_a_fixed_page_budget_even_with_a_continuation():
    transport = FeedTransport(
        feed_page(listing(11), cursor="next-1"),
        feed_page(listing(12), cursor="next-2"),
        feed_page(listing(13), cursor="next-3"),
        feed_page(listing(14)),
    )

    pages = list(transport.connector().pages())

    assert [page.listings[0].source_job_id for page in pages] == ["11", "12", "13"]
    assert len(transport.requests) == 3


def test_source_fact_normalization_omits_html_and_preserves_raw_evidence():
    job = listing(11)
    (page,) = FeedTransport(feed_page(job)).connector().pages()
    (item,) = page.listings

    assert item.record.source_url == "https://jobicy.com/jobs/11-backend-engineer"
    assert item.record.posted_at == datetime(2026, 11, 20, 9, tzinfo=UTC)
    assert item.record.salary_min == 90000
    assert item.record.salary_period == "yearly"
    assert item.record.location_text == "Anywhere"
    assert item.record.employment_type == "full_time"
    assert item.record.job_category == "software_engineering"
    assert "SQL & PostgreSQL" in item.record.description
    assert "alert(1)" not in item.record.description
    assert json.loads(item.raw)["jobDescription"] == job["jobDescription"]


def test_broken_or_unattributed_rows_are_counted_without_becoming_public_jobs():
    (page,) = (
        FeedTransport(
            feed_page(
                listing(11, jobTitle=""),
                listing(12, url="https://jobicy.com@evil.example/jobs/12"),
                listing(13, jobDescription="<script>ignored</script>"),
                listing(14),
            )
        )
        .connector()
        .pages()
    )

    assert page.rejected_count == 3
    assert [item.source_job_id for item in page.listings] == ["14"]


def test_blank_optional_location_is_unknown_and_invalid_database_text_is_rejected():
    (page,) = (
        FeedTransport(feed_page(listing(11, jobGeo=""), listing(12, jobTitle="Data\x00 Engineer")))
        .connector()
        .pages()
    )

    assert page.rejected_count == 1
    (job,) = page.listings
    assert job.source_job_id == "11" and job.record.location_text is None


@pytest.mark.parametrize(
    ("code", "headers", "error_code", "retry_after"),
    [
        (429, {"Retry-After": "5400"}, "rate_limited", 5400),
        (503, {"Retry-After": "7200"}, "upstream_unavailable", 7200),
        (302, {}, "upstream_http_error", None),
    ],
)
def test_http_errors_have_safe_codes_and_pass_through_retry_after(
    code, headers, error_code, retry_after
):
    from app.integrations.jobicy import JobicyError

    error = HTTPError("https://jobicy.com/api/jobs", code, "sensitive upstream text", headers, None)
    with pytest.raises(JobicyError) as failure:
        list(FeedTransport(error).connector().pages())

    assert failure.value.code == error_code
    assert failure.value.retry_after_seconds == retry_after
    assert "sensitive upstream text" not in str(failure.value)


@pytest.mark.parametrize("payload", [b"not-json", b"x" * (2 * 1024 * 1024 + 1), {"jobs": 123}])
def test_response_size_and_structure_are_bounded(payload):
    from app.integrations.jobicy import JobicyError

    with pytest.raises(JobicyError) as failure:
        list(FeedTransport(payload).connector().pages())

    assert failure.value.code in {"invalid_response", "response_too_large"}


def test_status_batches_accept_only_explicit_results_and_share_the_feed_rate_limit():
    transport = FeedTransport(
        feed_page(),
        {
            "success": True,
            "statusCode": 200,
            "apiVersion": "2.2.22",
            "checkedAt": "2026-11-20T11:00:00Z",
            "count": 3,
            "jobs": [
                {"id": 1, "status": "active"},
                {"id": 2, "status": "closed"},
                {"id": 3, "status": "unknown"},
            ],
        },
    )
    connector = transport.connector()
    list(connector.pages())

    assert connector.statuses(["1", "2", "3"]) == {"1": "active", "2": "closed", "3": "unknown"}
    status_url, status_time = transport.requests[1]
    assert status_url.path == "/api/jobs/status"
    assert parse_qs(status_url.query) == {"ids": ["1,2,3"]}
    assert status_time - transport.requests[0][1] >= 1


class SnapshotStore:
    def __init__(self):
        self.objects = {}

    def put(self, key, data, mime):
        self.objects[key] = (data, mime)

    def get(self, key):
        return self.objects[key][0]


@pytest.fixture
def sync_db(monkeypatch):
    from sqlalchemy import delete, select, update
    from sqlalchemy.orm import Session

    from app.db.engine import create_database_engine
    from app.db.jobs import Job, JobSource, SourceSyncRun
    from app.services import job_sync

    url = os.environ.get("CAREERAGENT_TEST_DATABASE_URL")
    if not url:
        pytest.skip(
            "Set CAREERAGENT_TEST_DATABASE_URL to a migrated disposable PostgreSQL database"
        )
    slug = f"jobicy-test-{uuid4().hex}"
    monkeypatch.setattr(job_sync, "SOURCE_SLUG", slug)
    engine = create_database_engine(url, 4)
    try:
        yield engine, slug
    finally:
        with Session(engine) as db, db.begin():
            source_id = db.scalar(select(JobSource.id).where(JobSource.slug == slug))
            if source_id is not None:
                db.execute(
                    update(Job).where(Job.source_id == source_id).values(current_snapshot_id=None)
                )
                db.execute(delete(Job).where(Job.source_id == source_id))
                db.execute(delete(SourceSyncRun).where(SourceSyncRun.source_id == source_id))
                db.execute(delete(JobSource).where(JobSource.id == source_id))
        engine.dispose()


def stored_jobs_and_runs(sync_db):
    from sqlalchemy import select
    from sqlalchemy.orm import Session

    from app.db.jobs import Job, JobSource, SourceSyncRun

    engine, slug = sync_db
    with Session(engine) as db:
        source = db.scalar(select(JobSource).where(JobSource.slug == slug))
        assert source is not None
        jobs = list(
            db.scalars(select(Job).where(Job.source_id == source.id).order_by(Job.source_job_id))
        )
        runs = list(
            db.scalars(
                select(SourceSyncRun)
                .where(SourceSyncRun.source_id == source.id)
                .order_by(SourceSyncRun.started_at)
            )
        )
        return source, jobs, runs


def test_incremental_sync_keeps_identity_and_versions_only_material_changes(sync_db):
    from sqlalchemy import select
    from sqlalchemy.orm import Session

    from app.db.jobs import JobChangeEvent, JobEvidence, JobSnapshot
    from app.services.job_sync import sync_jobicy

    engine, _ = sync_db
    snapshots = SnapshotStore()
    start = datetime(2026, 11, 26, 5, tzinfo=UTC)
    feed = FeedTransport(
        feed_page(listing(100)),
        feed_page(listing(100, companyLogo="https://example.com/changed-logo.png")),
        feed_page(listing(100, jobTitle="Senior Python Backend Engineer")),
    )
    connector = feed.connector()
    first = sync_jobicy(engine, connector, snapshots, clock=lambda: start)
    _, [initial], _ = stored_jobs_and_runs(sync_db)
    skipped = sync_jobicy(engine, connector, snapshots, clock=lambda: start + timedelta(minutes=59))
    second = sync_jobicy(engine, connector, snapshots, clock=lambda: start + timedelta(hours=1))
    third = sync_jobicy(engine, connector, snapshots, clock=lambda: start + timedelta(hours=2))

    assert (first.status, skipped.status, second.status, third.status) == (
        "succeeded",
        "skipped",
        "succeeded",
        "succeeded",
    )
    assert (first.changed_count, second.changed_count, third.changed_count) == (1, 0, 1)
    source, [job], runs = stored_jobs_and_runs(sync_db)
    assert len(feed.requests) == len(runs) == 3
    assert job.id == initial.id
    assert job.source_url == "https://jobicy.com/jobs/100-backend-engineer"
    assert job.first_seen_at == start
    assert (
        job.last_verified_at == source.last_success_at == third.next_attempt_at - timedelta(hours=1)
    )
    assert job.posted_at == datetime(2026, 11, 20, 9, tzinfo=UTC)
    assert job.visibility == "public" and job.owner_user_id is None
    assert source.access_policy["embedding_allowed"] is True
    with Session(engine) as db:
        versions = list(
            db.scalars(
                select(JobSnapshot)
                .where(JobSnapshot.job_id == job.id)
                .order_by(JobSnapshot.version)
            )
        )
        assert [version.version for version in versions] == [1, 2]
        assert job.current_snapshot_id == versions[1].id
        assert versions[1].fetch_metadata["connector_mapping_version"] == "jobicy-public-v1"
        assert len(snapshots.objects) == 2
        assert all(snapshots.objects[v.object_key][1] == "application/json" for v in versions)
        assert db.scalar(select(JobEvidence).where(JobEvidence.job_id == job.id)) is not None
        assert set(
            db.scalars(select(JobChangeEvent.change_type).where(JobChangeEvent.job_id == job.id))
        ) == {"new", "updated"}


def test_source_failure_preserves_jobs_and_schedules_provider_retry_after(sync_db):
    from app.services.job_sync import sync_jobicy

    engine, _ = sync_db
    snapshots = SnapshotStore()
    start = datetime(2026, 11, 26, 5, tzinfo=UTC)
    later = start + timedelta(hours=1)
    feed = FeedTransport(
        feed_page(listing(100)),
        HTTPError("https://jobicy.com/api/jobs", 429, "Too many", {"Retry-After": "7200"}, None),
    )
    connector = feed.connector()
    sync_jobicy(engine, connector, snapshots, clock=lambda: start)
    failure = sync_jobicy(engine, connector, snapshots, clock=lambda: later)

    source, [job], runs = stored_jobs_and_runs(sync_db)
    assert failure.status == runs[-1].status == "failed"
    assert failure.error_code == runs[-1].error_code == "rate_limited"
    assert job.is_listed and job.verification_status == "open_confirmed"
    assert job.last_verified_at == source.last_success_at == start
    assert source.next_attempt_at == later + timedelta(hours=2)
    assert (
        sync_jobicy(engine, connector, snapshots, clock=lambda: later + timedelta(hours=1)).status
        == "skipped"
    )


def test_status_checks_distinguish_closed_unknown_and_active_after_missing_feed_entries(sync_db):
    from sqlalchemy import select
    from sqlalchemy.orm import Session

    from app.db.jobs import JobChangeEvent
    from app.services.job_sync import sync_jobicy

    engine, _ = sync_db
    snapshots = SnapshotStore()
    start = datetime(2026, 11, 26, 5, tzinfo=UTC)
    later = start + timedelta(hours=1)
    feed = FeedTransport(
        feed_page(listing(101), listing(102), listing(103)),
        feed_page(),
        {
            "success": True,
            "checkedAt": "2026-11-26T06:00:00Z",
            "count": 3,
            "jobs": [
                {"id": 101, "status": "unknown"},
                {"id": 102, "status": "closed"},
                {"id": 103, "status": "active"},
            ],
        },
    )
    connector = feed.connector()
    sync_jobicy(engine, connector, snapshots, clock=lambda: start)
    result = sync_jobicy(engine, connector, snapshots, clock=lambda: later)

    _, [unknown, closed, active], _ = stored_jobs_and_runs(sync_db)
    assert result.status == "succeeded" and result.changed_count == 2
    assert unknown.verification_status == "suspected_removed" and not unknown.is_listed
    assert unknown.last_checked_at == later and unknown.last_verified_at == start
    assert closed.verification_status == "closed_confirmed" and not closed.is_listed
    assert closed.last_checked_at == closed.last_verified_at == later
    assert active.verification_status == "open_confirmed" and active.is_listed
    assert active.last_checked_at == active.last_verified_at == later
    with Session(engine) as db:
        assert set(
            db.scalars(
                select(JobChangeEvent.change_type).where(
                    JobChangeEvent.job_id.in_([unknown.id, closed.id])
                )
            )
        ) == {"new", "removed_suspected", "closed_confirmed"}


def test_format_failures_are_partial_only_when_useful_jobs_were_ingested(sync_db):
    from app.services.job_sync import sync_jobicy

    engine, _ = sync_db
    snapshots = SnapshotStore()
    at = datetime(2026, 11, 26, 5, tzinfo=UTC)
    feed = FeedTransport(feed_page(listing(100), listing(101, companyName="")))

    outcome = sync_jobicy(engine, feed.connector(), snapshots, clock=lambda: at)

    source, [job], [run] = stored_jobs_and_runs(sync_db)
    assert outcome.status == run.status == "partial"
    assert outcome.error_code == run.error_code == "invalid_listings"
    assert outcome.fetched_count == 2 and outcome.changed_count == 1
    assert job.source_job_id == "100" and source.last_success_at is None


def test_cli_help_is_available_without_storage_credentials(capsys):
    from app.ingest_jobs import main

    with pytest.raises(SystemExit) as result:
        main(["--help"])

    assert result.value.code == 0
    assert "mainland China" in capsys.readouterr().out


def test_missing_status_results_are_an_upstream_schema_failure():
    from app.integrations.jobicy import JobicyError

    transport = FeedTransport({"success": True, "jobs": [{"id": 9, "status": "closed"}]})

    with pytest.raises(JobicyError) as failure:
        transport.connector().statuses(["9", "10"])

    assert failure.value.code == "invalid_response"


def test_concurrent_worker_cannot_start_a_second_feed_pass(sync_db):
    from app.repositories.job_sync import lock_source
    from app.services.job_sync import sync_jobicy

    engine, slug = sync_db
    transport = FeedTransport()

    with lock_source(engine, slug) as locked:
        assert locked is not None
        attempt = sync_jobicy(engine, transport.connector(), SnapshotStore())

    assert attempt.status == "skipped" and attempt.error_code == "source_busy"
    assert not transport.requests


def test_snapshot_write_failure_rolls_back_only_the_uncommitted_job(sync_db):
    from app.domain.accounts import AccountError
    from app.services.job_sync import sync_jobicy

    class FailingStore(SnapshotStore):
        def put(self, key, data, mime):
            if json.loads(data)["id"] == 102:
                raise AccountError(503, "JOB_SNAPSHOT_UNAVAILABLE", "Unreachable")
            super().put(key, data, mime)

    engine, _ = sync_db
    transport = FeedTransport(feed_page(listing(101), listing(102)))
    result = sync_jobicy(engine, transport.connector(), FailingStore())

    source, [job], [run] = stored_jobs_and_runs(sync_db)
    assert result.status == run.status == "partial"
    assert run.error_code == "snapshot_write_failed"
    assert (run.fetched_count, run.changed_count) == (2, 1)
    assert job.source_job_id == "101" and job.current_snapshot_id is not None
    assert source.last_success_at is None


def test_abandoned_run_is_recovered_without_bypassing_interval_or_license(sync_db):
    from sqlalchemy import update
    from sqlalchemy.orm import Session

    from app.db.jobs import JobSource, SourceSyncRun
    from app.services.job_sync import sync_jobicy

    engine, slug = sync_db
    start = datetime(2026, 11, 26, 5, tzinfo=UTC)
    with Session(engine) as db, db.begin():
        source = JobSource(
            slug=slug,
            name="Jobicy",
            source_type="public_api",
            base_url="https://jobicy.com",
            enabled=False,
            license_status="pending",
            poll_interval_seconds=1,
            last_attempt_at=start,
        )
        db.add(source)
        db.flush()
        db.add(SourceSyncRun(source_id=source.id, started_at=start, status="running"))

    transport = FeedTransport()
    result = sync_jobicy(engine, transport.connector(), SnapshotStore(), clock=lambda: start)

    updated, _, [recovered] = stored_jobs_and_runs(sync_db)
    assert result.status == "skipped" and result.error_code == "source_disabled"
    assert not updated.enabled and updated.license_status == "pending"
    assert recovered.status == "failed" and recovered.error_code == "interrupted"
    assert recovered.finished_at == start
    with Session(engine) as db, db.begin():
        db.execute(
            update(JobSource)
            .where(JobSource.id == updated.id)
            .values(enabled=True, license_status="approved")
        )
    due = sync_jobicy(
        engine, transport.connector(), SnapshotStore(), clock=lambda: start + timedelta(minutes=30)
    )
    assert due.error_code == "poll_not_due" and due.next_attempt_at == start + timedelta(hours=1)
    assert not transport.requests
