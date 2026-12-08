from dataclasses import replace
from datetime import UTC, datetime
from hashlib import sha256
from uuid import UUID

from sqlalchemy import delete, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.api.job_contracts import (
    EvidenceLine,
    ImportJob,
    JobChange,
    JobDetail,
    JobHistory,
    JobPage,
    JobQuery,
    JobSummary,
    SavedSearchItem,
    SaveJobSearch,
    SnapshotDetail,
    SnapshotSummary,
)
from app.core.config import Settings
from app.db.jobs import (
    Job,
    JobChangeEvent,
    JobEvidence,
    JobImport,
    JobSnapshot,
    JobSource,
    SavedJobSearch,
)
from app.domain.accounts import AccountError
from app.domain.jobs import SKILL_TERMS, clean_job_text, parse_job, safe_display_url, searchable
from app.domain.recruitment import RecruitmentContext
from app.integrations import job_links
from app.integrations.job_embeddings import embedding_provider
from app.integrations.job_files import JobFiles
from app.repositories import jobs as repo
from app.repositories.job_retrieval import ranked_jobs
from app.services.account_data import require_active_owner
from app.services.accounts import require_rate_limit
from app.services.job_records import save_job_record
from app.services.matching import ranking
from app.services.recommendations import context as recommendation_context
from app.services.recommendations import recommendation_score


def _summary(
    job: Job, source_name: str | None, now: datetime, *, saved: bool = False
) -> JobSummary:
    return JobSummary.model_validate(
        {
            **{
                field: getattr(job, field)
                for field in JobSummary.model_fields
                if field not in {"source_name", "verification_status", "saved", "recommendation"}
            },
            "source_name": source_name
            or ("官方岗位采集" if job.shared_with_members else "岗位收录"),
            "verification_status": repo.verification_label(job, now),
            "saved": saved,
        }
    )


def find_jobs(db: Session, settings: Settings, owner: UUID | None, query: JobQuery) -> JobPage:
    if query.scope == "private" and owner is None:
        raise AccountError(401, "UNAUTHENTICATED", "请登录后查看已收录的岗位。")
    now = datetime.now(UTC)
    statement = repo.visible_jobs(owner, query.scope).where(Job.is_listed)
    if query.verification_status:
        statement = statement.where(repo.verification(now) == query.verification_status)
    else:
        if query.view == "recommended" and query.scope != "private":
            statement = statement.where(
                or_(repo.verification(now) == "open_confirmed", Job.visibility == "private")
            )
    for column, value in (
        (Job.location_text, query.city),
        (Job.company_name, query.company),
        (Job.job_category, query.category),
    ):
        if value:
            statement = statement.where(repo.literal_contains(column, value))
    for column, value in (
        (Job.employment_type, query.employment_type),
        (Job.employment_type, query.recruitment_category),
        (Job.degree_requirement, query.degree),
        (Job.graduation_year, query.graduation_year),
    ):
        if value is not None:
            statement = statement.where(column == value)
    if query.skill:
        key = searchable(query.skill)
        term = next(
            (
                skill
                for skill, aliases in SKILL_TERMS.items()
                if key in {searchable(alias) for alias in aliases}
            ),
            query.skill,
        )
        statement = statement.where(Job.skills.contains([term]))
    if query.posted_since:
        statement = statement.where(Job.posted_at >= repo.utc_start(query.posted_since))
    public_query = query.scope == "public" or (owner is None and query.scope == "all")
    embedder = embedding_provider(settings, search=True) if public_query and query.q else None
    use_profile = query.sort == "match" or (
        query.view == "recommended" and query.sort == "relevance" and not query.q
    )
    order = ranking(db, owner) if use_profile and owner else ()
    items, total, semantic = ranked_jobs(
        db,
        statement,
        query.q,
        sort="relevance" if query.sort == "match" and not order else query.sort,
        page=query.page,
        page_size=query.page_size,
        embedder=embedder,
        rank_order=order,
    )
    source_ids = {job.source_id for job in items if job.source_id}
    sources = dict(
        db.execute(select(JobSource.id, JobSource.name).where(JobSource.id.in_(source_ids)))
        .tuples()
        .all()
    )
    saved_ids = repo.saved_job_ids(db, owner, [job.id for job in items])
    skills, peers = recommendation_context(db, owner)
    summaries = []
    for job in items:
        summary = _summary(job, sources.get(job.source_id), now, saved=job.id in saved_ids)
        summary.recommendation = recommendation_score(
            job,
            summary.verification_status,
            skills,
            peers.get((job.salary_currency, job.salary_period), []),
        )
        summaries.append(summary)
    return JobPage(
        items=summaries,
        total=total,
        page=query.page,
        page_size=query.page_size,
        semantic_status=semantic,
        personalized=bool(order),
        company_facets=repo.campus_company_counts(db, owner, query.scope),
    )


def _require_job(db: Session, job_id: UUID, owner: UUID | None) -> Job:
    job = repo.visible_job(db, job_id, owner)
    if job is None:
        raise AccountError(404, "JOB_NOT_FOUND", "找不到该职位。")
    return job


def _require_snapshot(
    db: Session, job_id: UUID, snapshot_id: UUID, owner: UUID | None
) -> JobSnapshot:
    snapshot = repo.get_snapshot(db, job_id, snapshot_id)
    job = _require_job(db, job_id, owner)
    if snapshot is None or (
        job.shared_with_members
        and job.owner_user_id != owner
        and (
            job.member_shared_from_version is None
            or snapshot.version < job.member_shared_from_version
        )
    ):
        raise AccountError(404, "JOB_SNAPSHOT_NOT_FOUND", "找不到该岗位的这个版本。")
    return snapshot


def _snapshot_content(snapshot: JobSnapshot) -> dict:
    return {
        key: snapshot.extracted_fields[key]
        for key in ("description", "responsibilities", "requirements")
    }


def job_detail(db: Session, job_id: UUID, owner: UUID | None) -> JobDetail:
    job = _require_job(db, job_id, owner)
    assert job.current_snapshot_id is not None
    snapshot = _require_snapshot(db, job.id, job.current_snapshot_id, owner)
    source_name = (
        db.scalar(select(JobSource.name).where(JobSource.id == job.source_id))
        if job.source_id
        else None
    )
    evidence = db.scalars(
        select(JobEvidence)
        .where(
            JobEvidence.job_id == job.id,
            JobEvidence.snapshot_id == snapshot.id,
            JobEvidence.review_status != "rejected",
        )
        .order_by(JobEvidence.field_name, JobEvidence.char_start)
    )
    summary = _summary(
        job, source_name, datetime.now(UTC), saved=job.id in repo.saved_job_ids(db, owner, [job.id])
    )
    skills, peers = recommendation_context(db, owner)
    summary.recommendation = recommendation_score(
        job,
        summary.verification_status,
        skills,
        peers.get((job.salary_currency, job.salary_period), []),
    )
    return JobDetail(
        **summary.model_dump(),
        **_snapshot_content(snapshot),
        evidence=[EvidenceLine.model_validate(row) for row in evidence],
    )


def job_history(db: Session, job_id: UUID, owner: UUID | None) -> JobHistory:
    job = _require_job(db, job_id, owner)
    allowed = select(JobSnapshot.id).where(JobSnapshot.job_id == job_id)
    restricted = job.shared_with_members and job.owner_user_id != owner
    if restricted:
        allowed = allowed.where(JobSnapshot.version >= job.member_shared_from_version)
    snapshots = db.scalars(
        select(JobSnapshot).where(JobSnapshot.id.in_(allowed)).order_by(JobSnapshot.version.desc())
    )
    changes = db.scalars(
        select(JobChangeEvent)
        .where(
            JobChangeEvent.job_id == job_id,
            *(
                [
                    JobChangeEvent.new_snapshot_id.in_(allowed),
                    or_(
                        JobChangeEvent.old_snapshot_id.is_(None),
                        JobChangeEvent.old_snapshot_id.in_(allowed),
                    ),
                ]
                if restricted
                else []
            ),
        )
        .order_by(JobChangeEvent.detected_at.desc(), JobChangeEvent.id.desc())
    )
    return JobHistory(
        versions=[SnapshotSummary.model_validate(item) for item in snapshots],
        changes=[JobChange.model_validate(item) for item in changes],
    )


def snapshot_detail(
    db: Session, job_id: UUID, snapshot_id: UUID, owner: UUID | None
) -> SnapshotDetail:
    _require_job(db, job_id, owner)
    snapshot = _require_snapshot(db, job_id, snapshot_id, owner)
    return SnapshotDetail(
        **SnapshotSummary.model_validate(snapshot).model_dump(), **_snapshot_content(snapshot)
    )


def import_job(
    db: Session,
    settings: Settings,
    owner: UUID,
    payload: ImportJob,
    *,
    official: bool = False,
    recruitment_context: RecruitmentContext | None = None,
) -> JobDetail:
    if recruitment_context and not official:
        raise AccountError(403, "OFFICIAL_CONTEXT_REQUIRED", "招聘来源分类仅允许受控采集入口设置。")
    source_url = safe_display_url(payload.source_url, keep_fragment=True)
    if payload.source_url and source_url is None:
        raise AccountError(422, "JOB_LINK_UNAVAILABLE", "链接格式无效，请检查链接或粘贴 JD 文本。")
    if payload.text:
        parsed = parse_job(
            payload.text,
            source_url=source_url,
            source_kind="user_link" if source_url else "user_text",
        )
        raw, mime = payload.text.encode(), "text/plain; charset=utf-8"
    else:
        assert source_url is not None
        require_rate_limit(db, "job_link_import", str(owner), 8)
        linked = job_links.fetch_job_link(source_url)
        parsed, raw, mime = replace(linked.record, source_url=source_url), linked.raw, linked.mime
    overrides = {
        key: getattr(payload, key)
        for key in ("title", "company_name", "location_text")
        if getattr(payload, key)
    }
    if overrides:
        parsed = replace(parsed, **overrides)
    if recruitment_context:
        parsed = replace(parsed, employment_type=recruitment_context.category)
    import_key = source_url or clean_job_text(parsed.description)
    namespace = "official-link:" if official and source_url else "link:" if source_url else "text:"
    import_hash = sha256((namespace + import_key).encode()).hexdigest()
    now = datetime.now(UTC)
    with db.begin():
        require_active_owner(db, owner)
        entry = repo.lock_import(db, owner, import_hash)
        if entry and not official:
            previous = _require_job(db, entry.job_id, owner)
            if previous.shared_with_members:
                # Never let a normal paste mutate a previously shared catalogue record.
                entry.import_hash = sha256(
                    f"member-legacy:{entry.id}:{import_hash}".encode()
                ).hexdigest()
                db.flush()
                entry = None
        if entry:
            job = _require_job(db, entry.job_id, owner)
            parsed = replace(
                parsed,
                employment_type=parsed.employment_type or job.employment_type,
                posted_at=parsed.posted_at or job.posted_at,
            )
        else:
            job = Job(
                owner_user_id=owner,
                visibility="private",
                title=parsed.title,
                source_kind=parsed.source_kind,
                first_seen_at=now,
            )
            db.add(job)
            db.flush()
            db.add(
                JobImport(
                    user_id=owner,
                    job_id=job.id,
                    source_url=source_url,
                    input_type="link" if source_url else "text",
                    import_hash=import_hash,
                    parse_status="needs_review" if parsed.title == "导入的岗位" else "parsed",
                    imported_at=now,
                )
            )
        save_job_record(
            db,
            job,
            parsed,
            JobFiles(settings),
            now,
            raw=raw,
            mime=mime,
            fetch_metadata={"recruitment_context": recruitment_context.model_dump()}
            if recruitment_context
            else None,
        )
        if recruitment_context and not db.scalar(
            select(JobEvidence.id).where(
                JobEvidence.snapshot_id == job.current_snapshot_id,
                JobEvidence.field_name == "employment_type",
                JobEvidence.extraction_method == "source_metadata",
            )
        ):
            db.add(
                JobEvidence(
                    job_id=job.id,
                    snapshot_id=job.current_snapshot_id,
                    field_name="employment_type",
                    source_excerpt=recruitment_context.evidence,
                    extraction_method="source_metadata",
                )
            )
        if not payload.text:
            job.verification_status = "open_confirmed"
            job.last_verified_at = now
        return job_detail(db, job.id, owner)


def list_saved_searches(db: Session, owner: UUID) -> list[SavedSearchItem]:
    records = db.scalars(
        repo.saved_searches(owner)
        .order_by(SavedJobSearch.created_at.desc(), SavedJobSearch.id)
        .limit(100)
    )
    return [SavedSearchItem.model_validate(item) for item in records]


def save_search(db: Session, owner: UUID, payload: SaveJobSearch) -> SavedSearchItem:
    with db.begin():
        statement = insert(SavedJobSearch).values(
            user_id=owner,
            name=payload.name,
            filters=payload.filters.model_dump(
                mode="json", exclude_defaults=True, exclude={"page"}
            ),
        )
        row = db.scalars(
            statement.on_conflict_do_update(
                constraint="uq_saved_job_search_user_name",
                set_={"filters": statement.excluded.filters},
            ).returning(SavedJobSearch)
        ).one()
        return SavedSearchItem.model_validate(row)


def remove_saved_search(db: Session, owner: UUID, search_id: UUID) -> None:
    with db.begin():
        found = db.scalar(
            delete(SavedJobSearch)
            .where(SavedJobSearch.user_id == owner, SavedJobSearch.id == search_id)
            .returning(SavedJobSearch.id)
        )
        if found is None:
            raise AccountError(404, "SEARCH_NOT_FOUND", "找不到该搜索条件。")
