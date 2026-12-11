from datetime import date, datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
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


class SavedJob(Base):
    __tablename__ = "saved_jobs"
    __table_args__ = (Index("ix_saved_jobs_collaborative_job", "job_id", "created_at"),)
    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    job_id: Mapped[UUID] = mapped_column(
        ForeignKey("jobs.id", ondelete="CASCADE"), primary_key=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Application(Base):
    __tablename__ = "applications"
    __table_args__ = (
        Index(
            "uq_application_user_job",
            "user_id",
            "job_id",
            unique=True,
            postgresql_where=text("job_id IS NOT NULL"),
        ),
        Index("ix_applications_owner", "user_id", "is_archived", "updated_at"),
        Index(
            "ix_applications_collaborative_job",
            "job_id",
            "user_id",
            postgresql_where=text("job_id IS NOT NULL AND NOT is_archived"),
        ),
        CheckConstraint(
            "stage IN ('preparing','submitted','assessment','interview','offer',"
            "'rejected','withdrawn','closed')",
            name="ck_application_stage",
        ),
        CheckConstraint(
            "(job_id IS NOT NULL AND manual_company_name IS NULL AND manual_job_title IS NULL) OR "
            "(job_id IS NULL AND manual_company_name IS NOT NULL AND manual_job_title IS NOT NULL)",
            name="ck_application_origin",
        ),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    job_id: Mapped[UUID | None] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"))
    manual_company_name: Mapped[str | None] = mapped_column(String(200))
    manual_job_title: Mapped[str | None] = mapped_column(String(200))
    stage: Mapped[str] = mapped_column(String(20), server_default="preparing")
    applied_on: Mapped[date | None]
    next_action_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    notes: Mapped[str] = mapped_column(Text, server_default="")
    stage_notes: Mapped[dict] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    is_archived: Mapped[bool] = mapped_column(server_default=text("false"))
    version: Mapped[int] = mapped_column(server_default=text("1"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ApplicationEvent(Base):
    __tablename__ = "application_events"
    application_id: Mapped[UUID] = mapped_column(
        ForeignKey("applications.id", ondelete="CASCADE"), primary_key=True
    )
    seq: Mapped[int] = mapped_column(primary_key=True)
    from_stage: Mapped[str | None] = mapped_column(String(20))
    to_stage: Mapped[str] = mapped_column(String(20))
    changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    note: Mapped[str | None] = mapped_column(Text)


class JobSubscription(Base):
    __tablename__ = "subscriptions"
    __table_args__ = (
        Index("ix_subscriptions_owner", "user_id", "created_at"),
        UniqueConstraint("user_id", "target_job_id", name="uq_subscriptions_user_target"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    target_job_id: Mapped[UUID | None] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"))
    name: Mapped[str | None] = mapped_column(String(100))
    filter_json: Mapped[dict] = mapped_column(JSONB)
    frequency: Mapped[str] = mapped_column(String(12))
    enabled: Mapped[bool] = mapped_column(server_default=text("true"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    active_since: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class JobNotification(Base):
    __tablename__ = "notifications"
    __table_args__ = (
        UniqueConstraint("user_id", "job_change_event_id", name="uq_notification_user_change"),
        Index("ix_notification_owner_available", "user_id", "available_at"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    subscription_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("subscriptions.id", ondelete="SET NULL")
    )
    job_change_event_id: Mapped[UUID] = mapped_column(
        ForeignKey("job_change_events.id", ondelete="CASCADE")
    )
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
