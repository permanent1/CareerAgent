from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.accounts import Entity
from app.db.engine import Base


class Resume(Entity, Base):
    __tablename__ = "resumes"
    __table_args__ = (
        UniqueConstraint("user_id", "file_sha256", name="uq_resume_owner_sha"),
        UniqueConstraint("user_id", "id", name="uq_resume_owner_pair"),
        CheckConstraint(
            "parse_status IN ('draft','confirmed','deleting')", name="ck_resume_status"
        ),
    )

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    file_object_key: Mapped[str] = mapped_column(Text, unique=True)
    file_sha256: Mapped[str] = mapped_column(String(64))
    file_name: Mapped[str] = mapped_column(String(160))
    mime_type: Mapped[str] = mapped_column(String(32))
    file_size_bytes: Mapped[int]
    parsed_content: Mapped[dict[str, Any]] = mapped_column(JSONB)
    parse_status: Mapped[str] = mapped_column(String(24), server_default="draft")
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    parse_run_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("research_runs.id", ondelete="SET NULL", name="fk_resume_parse_run")
    )


class ProfileSkill(Entity, Base):
    __tablename__ = "profile_skills"
    __table_args__ = (
        ForeignKeyConstraint(
            ["user_id", "source_resume_id"], ["resumes.user_id", "resumes.id"], ondelete="CASCADE"
        ),
        UniqueConstraint(
            "user_id",
            "skill_key",
            "evidence_type",
            "source_resume_id",
            name="uq_profile_skill_source",
            postgresql_nulls_not_distinct=True,
        ),
        CheckConstraint(
            "evidence_type IN ('self_reported','resume_supported',"
            "'practice_completed','externally_verified')",
            name="ck_profile_skill_evidence_type",
        ),
        CheckConstraint(
            "(evidence_type = 'resume_supported') = (source_resume_id IS NOT NULL)",
            name="ck_profile_skill_resume_source",
        ),
        Index("ix_profile_skills_user", "user_id"),
    )

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    skill_key: Mapped[str] = mapped_column(String(100))
    skill_name: Mapped[str] = mapped_column(String(100))
    evidence_type: Mapped[str] = mapped_column(String(32))
    source_resume_id: Mapped[UUID | None]
    evidence_note: Mapped[str | None] = mapped_column(Text)
    allow_matching: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))


class JobMatchResult(Entity, Base):
    __tablename__ = "job_match_results"
    __table_args__ = (
        ForeignKeyConstraint(
            ["job_id", "snapshot_id"],
            ["job_snapshots.job_id", "job_snapshots.id"],
            ondelete="CASCADE",
        ),
        UniqueConstraint(
            "user_id",
            "job_id",
            "profile_version",
            "snapshot_id",
            "model_version",
            name="uq_job_match_version",
        ),
        Index("ix_job_match_user_job_calculated", "user_id", "job_id", "calculated_at"),
        CheckConstraint(
            "eligibility IN ('eligible','ineligible','unknown')", name="ck_job_match_eligibility"
        ),
    )

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    job_id: Mapped[UUID]
    snapshot_id: Mapped[UUID]
    profile_version: Mapped[int]
    eligibility: Mapped[str] = mapped_column(String(12))
    match_score: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    reasons: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    skills: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    skill_gaps: Mapped[list[str]] = mapped_column(JSONB)
    model_version: Mapped[str] = mapped_column(String(32))
    calculated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
