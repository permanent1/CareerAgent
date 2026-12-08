import json
from dataclasses import asdict
from datetime import datetime
from difflib import SequenceMatcher
from hashlib import sha256
from typing import Protocol

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.jobs import Job, JobChangeEvent, JobEvidence, JobSnapshot
from app.domain.jobs import PARSER_VERSION, SKILL_PATTERNS, JobRecord, relevant_excerpt, searchable
from app.repositories import jobs as repo

JOB_FIELDS = (
    "title",
    "company_name",
    "location_text",
    "job_category",
    "employment_type",
    "degree_requirement",
    "graduation_year",
    "min_experience_months",
    "salary_min",
    "salary_max",
    "salary_currency",
    "salary_period",
    "posted_at",
    "deadline_at",
    "source_url",
    "source_kind",
    "recruitment_url",
)


class SnapshotFiles(Protocol):
    def put(self, key: str, data: bytes, mime: str) -> None: ...


def _snapshot_fields(record: JobRecord) -> dict:
    return json.loads(json.dumps(asdict(record), ensure_ascii=False, default=str))


def _description_diff(old: str, new: str) -> dict:
    # Show relevant lines; the snapshot endpoint retains the exact full versions.
    old_lines, new_lines = old.splitlines(), new.splitlines()
    ops = SequenceMatcher(None, old_lines, new_lines).get_opcodes()
    before, after = [], []
    for action, a, b, c, d in ops:
        if action != "equal":
            before.extend(old_lines[a:b])
            after.extend(new_lines[c:d])
    return {"before": "\n".join(before)[:1600], "after": "\n".join(after)[:1600]}


def _changes(previous: JobSnapshot, snapshot: JobSnapshot) -> dict:
    old, new = previous.extracted_fields, snapshot.extracted_fields
    return {
        key: (
            _description_diff(old.get(key) or "", new.get(key) or "")
            if key == "description"
            else {"before": old.get(key), "after": new.get(key)}
        )
        for key in new
        if old.get(key) != new.get(key)
    }


def _evidence(
    job: Job, snapshot: JobSnapshot, record: JobRecord, reviewed: frozenset[str]
) -> list[JobEvidence]:
    sections = ("responsibilities", "requirements")
    values: list[tuple[str, str, str]] = [
        (field, line, "quoted_section") for field in sections for line in getattr(record, field)
    ]
    for field in (
        "title",
        "company_name",
        "location_text",
        "employment_type",
        "degree_requirement",
        "graduation_year",
        "min_experience_months",
    ):
        if field in reviewed:
            values.append((field, getattr(record, field), "admin_reviewed"))
            continue
        excerpt = relevant_excerpt(record, field)
        if excerpt:
            values.append((field, excerpt, "quoted_rule"))
        elif (
            field in {"title", "company_name", "location_text"}
            and getattr(record, field)
            and job.visibility == "public"
        ):
            values.append((field, getattr(record, field), "source_metadata"))
    lines = record.description.splitlines()
    for skill in record.skills:
        pattern = SKILL_PATTERNS.get(skill)
        example = next((line.strip() for line in lines if pattern and pattern.search(line)), None)
        if example:
            # Keep the matched skill visible when trimming lengthy descriptions.
            hit = pattern.search(example) if pattern else None
            start = max(0, (hit.start() if hit else 0) - 220)
            values.append(("skills", example[start : start + 600], "quoted_skill"))
    if job.visibility == "public":
        for field in ("salary_min", "salary_max", "posted_at", "deadline_at"):
            if (value := getattr(record, field)) is not None:
                values.append((field, str(value), "source_metadata"))
    evidence = []
    for field, excerpt, method in dict.fromkeys(values):
        offset = record.description.find(excerpt) if method.startswith("quoted_") else -1
        evidence.append(
            JobEvidence(
                job_id=job.id,
                snapshot_id=snapshot.id,
                field_name=field,
                source_excerpt=excerpt,
                source_url=record.source_url,
                extraction_method=method,
                char_start=offset if offset >= 0 else None,
                char_end=offset + len(excerpt) if offset >= 0 else None,
            )
        )
    return evidence


def save_job_record(
    db: Session,
    job: Job,
    record: JobRecord,
    snapshots: SnapshotFiles | None,
    now: datetime,
    *,
    raw: bytes,
    mime: str,
    fetch_metadata: dict[str, object] | None = None,
    original: JobSnapshot | None = None,
    reviewed: frozenset[str] = frozenset(),
) -> bool:
    payload = _snapshot_fields(record)
    content_hash = sha256(
        json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()
    previous = (
        repo.get_snapshot(db, job.id, job.current_snapshot_id) if job.current_snapshot_id else None
    )
    same_recruitment_context = (
        not fetch_metadata
        or "recruitment_context" not in fetch_metadata
        or (
            previous is not None
            and previous.fetch_metadata.get("recruitment_context")
            == fetch_metadata["recruitment_context"]
        )
    )
    if previous and previous.content_hash == content_hash and same_recruitment_context:
        return False

    version = previous.version + 1 if previous else 1
    # The raw digest prevents a retry from overwriting a different snapshot.
    if original:
        key, mime = original.object_key, original.original_mime_type
    else:
        assert snapshots is not None
        key = f"jobs/{job.id}/{version}/{sha256(raw).hexdigest()}"
        snapshots.put(key, raw, mime)
    snapshot = JobSnapshot(
        job_id=job.id,
        version=version,
        content_hash=content_hash,
        source_url=record.source_url,
        object_key=key,
        original_mime_type=mime,
        fetched_at=now,
        source_published_at=record.posted_at,
        extracted_fields=payload,
        parser_version=PARSER_VERSION,
        fetch_metadata=fetch_metadata or {},
    )
    db.add(snapshot)
    db.flush()
    if record.company_name and job.visibility == "public":
        job.company_id = repo.company_id(db, record.company_name)
    for field in JOB_FIELDS:
        setattr(job, field, getattr(record, field))
    job.skills = list(record.skills)
    job.description_summary = (
        " ".join(record.responsibilities or (record.description,))[:360] or None
    )
    job.search_text = searchable(
        "\n".join(
            filter(
                None,
                (
                    record.title,
                    record.company_name,
                    record.location_text,
                    record.job_category,
                    " ".join(record.skills),
                    record.description,
                ),
            )
        )
    )
    job.current_snapshot_id = snapshot.id
    evidence = _evidence(job, snapshot, record, reviewed)
    if original:
        statuses = {
            (row.field_name, row.source_excerpt, row.extraction_method): row.review_status
            for row in db.scalars(
                select(JobEvidence).where(
                    JobEvidence.job_id == job.id,
                    JobEvidence.snapshot_id == original.id,
                    JobEvidence.review_status != "pending",
                )
            )
        }
        for line in evidence:
            status = statuses.get((line.field_name, line.source_excerpt, line.extraction_method))
            if status:
                line.review_status = status
    db.add_all(evidence)
    if previous:
        db.add(
            JobChangeEvent(
                job_id=job.id,
                old_snapshot_id=previous.id,
                new_snapshot_id=snapshot.id,
                change_type="updated",
                change_fingerprint=sha256(f"{previous.id}:{snapshot.id}".encode()).hexdigest(),
                diff_summary=_changes(previous, snapshot),
                detected_at=now,
            )
        )
    else:
        db.add(
            JobChangeEvent(
                job_id=job.id,
                new_snapshot_id=snapshot.id,
                change_type="new",
                change_fingerprint=sha256(str(snapshot.id).encode()).hexdigest(),
                diff_summary={},
                detected_at=now,
            )
        )
    db.flush()
    return True
