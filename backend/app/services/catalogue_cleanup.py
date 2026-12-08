"""Operator-only removal of reviewed, unlisted jobs with unknown campus category.

The caller holds maintenance locks, stops writers, persists the returned storage
manifest before committing, and retries storage cleanup after commit. User history
is never cascade-deleted: referenced jobs/snapshots become small deletion markers.
"""

import json
import re
from datetime import UTC, datetime
from hashlib import sha256
from uuid import UUID, uuid4

from sqlalchemy import MetaData, Table, delete, inspect, select, text
from sqlalchemy.orm import Session

from app.db.accounts import User
from app.db.admin import AdminAudit
from app.db.jobs import Job, JobChangeEvent, JobEvidence, JobImport, JobSnapshot
from app.domain.accounts import AccountError

DELETION_NOTICE = "该岗位无法确认校园招聘类别，原文已删除；仅保留既有用户记录所需的历史引用。"
UUID_PATTERN = re.compile(r"\b[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}\b")
OPERATIONAL = {
    "jobs",
    "job_snapshots",
    "job_evidence",
    "job_change_events",
    "job_embeddings",
    "job_imports",
}
HISTORY_JSON = {
    "research_runs",
    "research_tasks",
    "research_reports",
    "run_events",
    "learning_plans",
    "job_match_results",
    "notifications",
    "user_feedback",
}


def _history_references(db: Session, candidates: dict[str, set[UUID]]) -> dict[str, set[UUID]]:
    """Inspect actual FKs, including extension tables, plus immutable JSON citations."""
    protected: dict[str, set[UUID]] = {name: set() for name in candidates}
    inspector, metadata = inspect(db.get_bind()), MetaData()
    for name in inspector.get_table_names():
        if name in OPERATIONAL:
            continue
        foreign = [
            fk for fk in inspector.get_foreign_keys(name) if fk["referred_table"] in candidates
        ]
        if not foreign and name not in HISTORY_JSON:
            continue
        table = Table(name, metadata, autoload_with=db.connection())
        for fk in foreign:
            target = fk["referred_table"]
            for local, remote in zip(
                fk["constrained_columns"], fk["referred_columns"], strict=True
            ):
                if remote == "id":
                    protected[target].update(
                        db.scalars(
                            select(table.c[local]).where(table.c[local].in_(candidates[target]))
                        )
                    )
        if name in HISTORY_JSON:
            columns = [col for col in table.c if col.type.__class__.__name__ in {"JSON", "JSONB"}]
            if name == "user_feedback":
                columns.append(table.c.target_id)
            if columns:
                for row in db.execute(select(*columns)):
                    ids = {
                        UUID(value)
                        for value in UUID_PATTERN.findall(json.dumps(list(row), default=str))
                    }
                    for target in protected:
                        protected[target].update(ids & candidates[target])
    return protected


def purge_unconfirmed_jobs(
    db: Session, actor: UUID, reviewed: list[dict], *, operation_id: UUID | None = None
) -> dict:
    """Validate the entire reviewed batch before mutation; transaction is caller-owned."""
    operation_id = operation_id or uuid4()
    user = db.get(User, actor)
    if (
        not user
        or user.role != "admin"
        or user.status != "active"
        or user.deleted_at
        or not user.email_verified_at
    ):
        raise AccountError(403, "ADMIN_REQUIRED", "仅管理员可以清理目录。")
    ids = [UUID(row["id"]) for row in reviewed]
    if not ids or len(set(ids)) != len(ids):
        raise ValueError("A nonempty, duplicate-free reviewed batch is required")
    jobs = list(db.scalars(select(Job).where(Job.id.in_(ids)).order_by(Job.id).with_for_update()))
    expected = {UUID(row["id"]): row for row in reviewed}
    if len(jobs) != len(ids):
        raise ValueError("Reviewed job is missing; use the saved storage manifest for retries")
    for job in jobs:
        row = expected[job.id]
        if not (
            row.get("reason") == "campus_category_unconfirmed"
            and not job.is_listed
            and job.employment_type is None
            and (
                job.visibility == "public"
                or (job.shared_with_members and job.owner_user_id == actor)
            )
            and str(job.current_snapshot_id) == row["snapshot_id"]
            and job.title == row["title"]
            and job.source_url == row["source_url"]
        ):
            raise ValueError("Reviewed job changed or is outside the approved catalogue scope")
    snapshots = list(db.scalars(select(JobSnapshot).where(JobSnapshot.job_id.in_(ids))))
    evidence = list(db.scalars(select(JobEvidence).where(JobEvidence.job_id.in_(ids))))
    events = list(db.scalars(select(JobChangeEvent).where(JobChangeEvent.job_id.in_(ids))))
    protected = _history_references(
        db,
        {
            "jobs": set(ids),
            "job_snapshots": {s.id for s in snapshots},
            "job_evidence": {e.id for e in evidence},
            "job_change_events": {e.id for e in events},
        },
    )
    for item in evidence:
        if item.id in protected["job_evidence"]:
            protected["job_snapshots"].add(item.snapshot_id)
    for event in events:
        if event.id in protected["job_change_events"]:
            protected["jobs"].add(event.job_id)
            protected["job_snapshots"].update(
                s for s in (event.old_snapshot_id, event.new_snapshot_id) if s
            )
    for snapshot in snapshots:
        if snapshot.id in protected["job_snapshots"]:
            protected["jobs"].add(snapshot.job_id)
    for job in jobs:
        if job.id in protected["jobs"] and job.current_snapshot_id:
            protected["job_snapshots"].add(job.current_snapshot_id)
    kept, retained = protected["jobs"], protected["job_snapshots"]
    # No unrelated snapshot may share an object about to be removed or overwritten.
    keys = {s.object_key for s in snapshots}
    if db.scalar(
        select(JobSnapshot.id)
        .where(JobSnapshot.job_id.not_in(ids), JobSnapshot.object_key.in_(keys))
        .limit(1)
    ):
        raise ValueError("Snapshot objects are shared outside the reviewed batch")
    now, marker = datetime.now(UTC), DELETION_NOTICE.encode()
    operations: dict[str, dict] = {}
    for snapshot in snapshots:
        operation = operations.setdefault(
            snapshot.object_key, {"key": snapshot.object_key, "operation": "delete"}
        )
        if snapshot.id in retained:
            operation["operation"] = "marker"
        if snapshot.id in retained:
            snapshot.extracted_fields = {
                "description": DELETION_NOTICE,
                "responsibilities": [],
                "requirements": [],
            }
            snapshot.fetch_metadata = {
                "content_deleted": True,
                "reason": "campus_category_unconfirmed",
                "deleted_at": now.isoformat(),
                "previous_content_hash": snapshot.content_hash,
            }
            snapshot.content_hash = sha256(marker).hexdigest()
            snapshot.original_mime_type, snapshot.parser_version = "text/plain", "deleted-v1"
    # Preserve quoted evidence used by user reports; discard unrelated extracted text.
    db.execute(
        delete(JobEvidence).where(
            JobEvidence.job_id.in_(ids), JobEvidence.id.not_in(protected["job_evidence"])
        )
    )
    db.execute(
        delete(JobChangeEvent).where(
            JobChangeEvent.job_id.in_(ids), JobChangeEvent.id.not_in(protected["job_change_events"])
        )
    )
    db.execute(
        text("DELETE FROM job_embeddings WHERE job_id=ANY(CAST(:ids AS uuid[]))"),
        {"ids": [str(i) for i in ids]},
    )
    db.execute(delete(JobImport).where(JobImport.job_id.in_(ids)))
    for job in jobs:
        if job.id not in kept:
            job.current_snapshot_id = None
        else:
            job.description_summary, job.search_text, job.skills = DELETION_NOTICE, "", []
            job.verification_status, job.shared_with_members = "unverified", False
        db.add(
            AdminAudit(
                actor_user_id=actor,
                action="job.unconfirmed_purged",
                target_type="job",
                target_id=job.id,
                reason="按用户要求删除无法确认校招类别的岗位",
                before_summary={"is_listed": False},
                after_summary={
                    "state": "history_stub" if job.id in kept else "deleted",
                    "database_content_deleted": True,
                    "storage_manifest_required": True,
                },
                request_id=str(operation_id),
            )
        )
    db.flush()
    db.execute(
        delete(JobSnapshot).where(JobSnapshot.job_id.in_(ids), JobSnapshot.id.not_in(retained))
    )
    db.execute(delete(Job).where(Job.id.in_(set(ids) - kept)))
    db.flush()
    return {
        "reviewed": len(ids),
        "deleted_jobs": len(ids) - len(kept),
        "history_stubs": len(kept),
        "deleted_snapshots": len(snapshots) - len(retained),
        "marker_snapshots": len(retained),
        "preserved_evidence": len(protected["job_evidence"]),
        "objects": list(operations.values()),
    }
