from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.orm import Session

from app.api.admin_contracts import (
    JobVerification,
    JobVerificationItem,
    JobVerificationResult,
)
from app.db.jobs import Job
from app.integrations.job_links import check_job_link
from app.repositories.jobs import visible_jobs
from app.services.admin import audit


def verify_jobs(
    db: Session, actor: UUID, request_id: str, body: JobVerification
) -> JobVerificationResult:
    ids = list(dict.fromkeys(body.job_ids))
    with db.begin():
        targets = list(
            db.execute(
                visible_jobs(actor).with_only_columns(Job.id, Job.source_url).where(Job.id.in_(ids))
            )
        )
    if body.mode == "check":
        with ThreadPoolExecutor(max_workers=5) as executor:
            checks = list(
                executor.map(lambda row: bool(row[1]) and check_job_link(row[1]), targets)
            )
    else:
        checks = [True] * len(targets)
    outcomes = dict(zip((row[0] for row in targets), checks, strict=True))
    now = datetime.now(UTC)
    with db.begin():
        for job in db.scalars(
            visible_jobs(actor).where(Job.id.in_(list(outcomes))).with_for_update()
        ):
            before = {
                "verification_status": job.verification_status,
                "last_verified_at": job.last_verified_at.isoformat()
                if job.last_verified_at
                else None,
            }
            if outcomes[job.id]:
                job.verification_status = "open_confirmed"
                job.last_verified_at = now
                job.is_listed = True
            else:
                job.verification_status = "suspected_removed"
            audit(
                db,
                actor,
                request_id,
                "job.verify",
                "job",
                job.id,
                "管理员手动核验" if body.mode == "mark" else "管理员检查来源链接",
                before,
                {
                    "verification_status": job.verification_status,
                    "last_verified_at": (
                        job.last_verified_at.isoformat() if job.last_verified_at else None
                    ),
                },
            )
    return JobVerificationResult(
        items=[
            JobVerificationItem(
                job_id=identifier,
                status="verified" if outcomes.get(identifier) else "unavailable",
            )
            for identifier in ids
        ]
    )
