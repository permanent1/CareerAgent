from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.db.resumes import JobMatchResult, ProfileSkill, Resume


def owned_resumes(owner: UUID):
    return select(Resume).where(Resume.user_id == owner)


def owned_resume(db: Session, owner: UUID, resume_id: UUID, *, lock: bool = False) -> Resume | None:
    statement = owned_resumes(owner).where(Resume.id == resume_id)
    return db.scalar(statement.with_for_update() if lock else statement)


def skills_for_user(owner: UUID):
    return select(ProfileSkill).where(ProfileSkill.user_id == owner)


def matches_for_user(owner: UUID, job_id: UUID):
    return select(JobMatchResult).where(
        JobMatchResult.user_id == owner, JobMatchResult.job_id == job_id
    )


def forget_match_history(db: Session, owner: UUID) -> None:
    db.execute(delete(JobMatchResult).where(JobMatchResult.user_id == owner))
