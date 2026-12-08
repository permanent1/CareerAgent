from datetime import date, datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.engine import Base


class Skill(Base):
    __tablename__ = "skills"

    id: Mapped[UUID] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(60), unique=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    category: Mapped[str] = mapped_column(String(40))
    aliases: Mapped[list[str]] = mapped_column(JSONB)
    guide: Mapped[dict] = mapped_column(JSONB)
    version: Mapped[int] = mapped_column(server_default=text("1"))


class SkillPrerequisite(Base):
    __tablename__ = "skill_prerequisites"
    __table_args__ = (
        CheckConstraint("skill_id <> prerequisite_skill_id", name="ck_skill_not_own_prerequisite"),
    )

    skill_id: Mapped[UUID] = mapped_column(
        ForeignKey("skills.id", ondelete="CASCADE"), primary_key=True
    )
    prerequisite_skill_id: Mapped[UUID] = mapped_column(
        ForeignKey("skills.id", ondelete="CASCADE"), primary_key=True
    )


class LearningResource(Base):
    __tablename__ = "learning_resources"

    id: Mapped[UUID] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(Text)
    url: Mapped[str] = mapped_column(Text, unique=True)
    provider: Mapped[str] = mapped_column(String(80))
    resource_type: Mapped[str] = mapped_column(String(24))
    language: Mapped[str] = mapped_column(String(12))
    review_status: Mapped[str] = mapped_column(String(20))
    last_checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class SkillResource(Base):
    __tablename__ = "skill_resources"

    skill_id: Mapped[UUID] = mapped_column(
        ForeignKey("skills.id", ondelete="CASCADE"), primary_key=True
    )
    resource_id: Mapped[UUID] = mapped_column(
        ForeignKey("learning_resources.id", ondelete="CASCADE"), primary_key=True
    )


class SkillFeedback(Base):
    __tablename__ = "skill_feedback"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    skill_id: Mapped[UUID] = mapped_column(ForeignKey("skills.id"))
    evidence_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("job_evidence.id", ondelete="SET NULL")
    )
    message: Mapped[str] = mapped_column(Text)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class LearningProgress(Base):
    __tablename__ = "user_skill_progress"

    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    skill_id: Mapped[UUID] = mapped_column(ForeignKey("skills.id"), primary_key=True)
    learning_status: Mapped[str] = mapped_column(String(20), server_default="not_started")
    self_assessment: Mapped[str | None] = mapped_column(String(16))
    notes: Mapped[str] = mapped_column(Text, server_default="")
    allow_matching: Mapped[bool] = mapped_column(server_default=text("false"))
    passed_practice: Mapped[bool] = mapped_column(server_default=text("false"))
    version: Mapped[int] = mapped_column(server_default=text("1"))
    last_studied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class LearningPlan(Base):
    __tablename__ = "learning_plans"
    __table_args__ = (Index("ix_learning_plan_owner_created", "user_id", "created_at"),)

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    title: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), server_default="draft")
    version: Mapped[int] = mapped_column(server_default=text("1"))
    weekly_minutes: Mapped[int]
    target_date: Mapped[date]
    generation_params: Mapped[dict] = mapped_column(JSONB)
    based_on_profile_version: Mapped[int | None]
    parent_plan_id: Mapped[UUID | None]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class LearningPlanJob(Base):
    __tablename__ = "learning_plan_jobs"
    __table_args__ = (
        ForeignKeyConstraint(
            ["job_id", "snapshot_id"],
            ["job_snapshots.job_id", "job_snapshots.id"],
            ondelete="CASCADE",
        ),
    )

    plan_id: Mapped[UUID] = mapped_column(
        ForeignKey("learning_plans.id", ondelete="CASCADE"), primary_key=True
    )
    job_id: Mapped[UUID] = mapped_column(primary_key=True)
    snapshot_id: Mapped[UUID]


class LearningPlanItem(Base):
    __tablename__ = "learning_plan_items"
    __table_args__ = (
        UniqueConstraint(
            "plan_id",
            "position",
            name="uq_learning_plan_position",
            deferrable=True,
            initially="DEFERRED",
        ),
    )

    plan_id: Mapped[UUID] = mapped_column(
        ForeignKey("learning_plans.id", ondelete="CASCADE"), primary_key=True
    )
    skill_id: Mapped[UUID] = mapped_column(ForeignKey("skills.id"), primary_key=True)
    position: Mapped[int]
    estimated_minutes: Mapped[int]
    prerequisites: Mapped[list[str]] = mapped_column(JSONB)


class PracticeQuestion(Base):
    __tablename__ = "practice_questions"
    __table_args__ = (Index("ix_practice_question_skill", "skill_id"),)

    id: Mapped[UUID] = mapped_column(primary_key=True)
    skill_id: Mapped[UUID] = mapped_column(ForeignKey("skills.id"))
    question_type: Mapped[str] = mapped_column(String(16))
    prompt: Mapped[str] = mapped_column(Text)
    options: Mapped[list[str]] = mapped_column(JSONB)
    answer_key: Mapped[int | None]
    explanation: Mapped[str] = mapped_column(Text)
    review_status: Mapped[str] = mapped_column(String(20))
    version: Mapped[int] = mapped_column(server_default=text("1"))


class PracticeAttempt(Base):
    __tablename__ = "practice_attempts"
    __table_args__ = (
        Index("ix_practice_attempt_owner_question", "user_id", "question_id", "submitted_at"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    question_id: Mapped[UUID] = mapped_column(ForeignKey("practice_questions.id"))
    answer: Mapped[dict] = mapped_column(JSONB)
    passed: Mapped[bool | None]
    feedback: Mapped[str] = mapped_column(Text)
    question_version: Mapped[int]
    submitted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class TutorSession(Base):
    __tablename__ = "learning_sessions"
    __table_args__ = (
        Index("ix_learning_session_owner_skill", "user_id", "skill_id", "updated_at"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    skill_id: Mapped[UUID] = mapped_column(ForeignKey("skills.id"))
    last_seq: Mapped[int] = mapped_column(server_default=text("0"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class TutorMessage(Base):
    __tablename__ = "learning_messages"

    session_id: Mapped[UUID] = mapped_column(
        ForeignKey("learning_sessions.id", ondelete="CASCADE"), primary_key=True
    )
    seq: Mapped[int] = mapped_column(primary_key=True)
    role: Mapped[str] = mapped_column(String(12))
    content: Mapped[str] = mapped_column(Text)
    citation_resource_ids: Mapped[list[str]] = mapped_column(JSONB)
    depth: Mapped[str] = mapped_column(String(16))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
