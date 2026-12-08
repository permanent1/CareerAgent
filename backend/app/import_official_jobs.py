"""Import an operator-collected official feed through the normal private-job service."""

import argparse
import json
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.api.job_contracts import ImportJob
from app.core.config import Settings
from app.db.accounts import User
from app.db.admin import AdminAudit
from app.db.jobs import Job, JobSnapshot
from app.domain.recruitment import RecruitmentContext
from app.services.jobs import import_job


class CapturedJob(ImportJob):
    observed_at: AwareDatetime
    recruitment_context: RecruitmentContext | None = None


class CapturedFeed(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    collected_at: AwareDatetime
    jobs: list[CapturedJob] = Field(max_length=10_000)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Import an official collection into an admin's account"
    )
    parser.add_argument("feed", type=Path)
    parser.add_argument("--owner", required=True, help="Existing verified administrator email")
    parser.add_argument(
        "--retire", type=Path, help="Optional reviewed exclusions; never deletes records"
    )
    args = parser.parse_args()
    feed = CapturedFeed.model_validate_json(args.feed.read_text(encoding="utf-8-sig"))
    if any(job.recruitment_context is None for job in feed.jobs):
        raise SystemExit(
            "Campus catalogue imports require source-backed recruitment_context for every job"
        )
    settings = Settings()
    if settings.database_url is None:
        raise SystemExit("Database is not configured")
    engine = create_engine(settings.database_url.get_secret_value())
    with Session(engine) as db:
        owner = db.scalar(select(User).where(User.email == args.owner))
        if (
            owner is None
            or owner.role != "admin"
            or owner.status != "active"
            or owner.deleted_at is not None
            or owner.email_verified_at is None
        ):
            raise SystemExit("The owner must be an active verified administrator")
        owner_id = owner.id
    now = datetime.now(UTC)
    if any(job.observed_at > now + timedelta(minutes=5) for job in feed.jobs):
        raise SystemExit("Feed contains an observation in the future")
    counts: Counter[str] = Counter()
    verified, old = 0, 0
    for captured in feed.jobs:
        payload = ImportJob.model_validate(
            captured.model_dump(exclude={"observed_at", "recruitment_context"})
        )
        with Session(engine) as db:
            result = import_job(
                db,
                settings,
                owner_id,
                payload,
                official=True,
                recruitment_context=captured.recruitment_context,
            )
        with Session(engine) as db, db.begin():
            shared = db.get(Job, result.id, with_for_update=True)
            if shared is None or shared.owner_user_id != owner_id:
                raise RuntimeError("Imported job ownership changed")
            if not shared.shared_with_members or shared.member_shared_from_version is None:
                shared.shared_with_members = True
                shared.member_shared_from_version = db.get(
                    JobSnapshot, shared.current_snapshot_id
                ).version
                db.add(
                    AdminAudit(
                        actor_user_id=owner_id,
                        action="job.member_shared",
                        target_type="job",
                        target_id=shared.id,
                        reason="管理员官方采集岗位供登录成员查看",
                        before_summary={"shared_with_members": False},
                        after_summary={"shared_with_members": True},
                        request_id=str(uuid4()),
                    )
                )
        counts[payload.company_name or "unknown"] += 1
        if now - captured.observed_at > timedelta(days=1):
            old += 1
            continue
        with Session(engine) as db, db.begin():
            job = db.scalar(
                select(Job)
                .where(
                    Job.id == result.id,
                    Job.owner_user_id == owner_id,
                )
                .with_for_update()
            )
            if job is None:
                raise RuntimeError("Imported job ownership changed")
            job.first_seen_at = min(job.first_seen_at, captured.observed_at)
            if job.last_verified_at is None or job.last_verified_at <= captured.observed_at:
                before = {"verification_status": job.verification_status}
                job.verification_status = "open_confirmed"
                job.last_verified_at = captured.observed_at
                db.add(
                    AdminAudit(
                        actor_user_id=owner_id,
                        action="job.official_observation",
                        target_type="job",
                        target_id=job.id,
                        reason="官方页面或公开接口实际采集；使用原始观察时间核验",
                        before_summary=before,
                        after_summary={"last_verified_at": captured.observed_at.isoformat()},
                        request_id=str(uuid4()),
                    )
                )
            verified += 1
    hidden = 0
    if args.retire:
        exclusions = json.loads(args.retire.read_text(encoding="utf-8-sig"))
        for exclusion in exclusions:
            with Session(engine) as db, db.begin():
                job = db.scalar(
                    select(Job)
                    .where(
                        Job.owner_user_id == owner_id,
                        Job.source_url == exclusion["source_url"],
                        Job.title == exclusion["title"],
                    )
                    .with_for_update()
                )
                if job is None or not job.is_listed:
                    continue
                job.is_listed = False
                db.add(
                    AdminAudit(
                        actor_user_id=owner_id,
                        action="job.collection_hidden",
                        target_type="job",
                        target_id=job.id,
                        reason=exclusion["reason"],
                        before_summary={"is_listed": True},
                        after_summary={"is_listed": False},
                        request_id=str(uuid4()),
                    )
                )
                hidden += 1
    print(
        json.dumps(
            {
                "saved": dict(counts),
                "verified": verified,
                "old_observations_not_reverified": old,
                "hidden": hidden,
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
