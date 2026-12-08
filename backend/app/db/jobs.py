from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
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

EMPTY_OBJECT = text("'{}'::jsonb")


class Company(Entity, Base):
    __tablename__ = "companies"

    canonical_name: Mapped[str] = mapped_column(Text, unique=True)
    display_name: Mapped[str] = mapped_column(Text)
    aliases: Mapped[list[str]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    website_url: Mapped[str | None] = mapped_column(Text)
    industry: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), server_default="active")


class JobSource(Entity, Base):
    __tablename__ = "job_sources"
    __table_args__ = (
        CheckConstraint(
            "license_status IN ('approved','pending','disabled')", name="ck_job_sources_license"
        ),
        CheckConstraint(
            "NOT enabled OR license_status = 'approved'", name="ck_job_sources_enabled"
        ),
        CheckConstraint("poll_interval_seconds > 0", name="ck_job_sources_interval"),
    )

    slug: Mapped[str] = mapped_column(String(64), unique=True)
    market: Mapped[str | None] = mapped_column(String(2))
    company_id: Mapped[UUID | None] = mapped_column(ForeignKey("companies.id"))
    name: Mapped[str] = mapped_column(Text)
    source_type: Mapped[str] = mapped_column(String(32))
    base_url: Mapped[str] = mapped_column(Text)
    access_policy: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=EMPTY_OBJECT)
    license_status: Mapped[str] = mapped_column(String(24), server_default="pending")
    enabled: Mapped[bool] = mapped_column(server_default=text("false"))
    poll_interval_seconds: Mapped[int] = mapped_column(server_default=text("3600"))
    last_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class SourceSyncRun(Entity, Base):
    __tablename__ = "source_sync_runs"
    __table_args__ = (
        CheckConstraint(
            "status IN ('running','succeeded','failed','partial')",
            name="ck_source_sync_runs_status",
        ),
        Index("ix_source_sync_runs_source_started", "source_id", "started_at"),
    )

    source_id: Mapped[UUID] = mapped_column(ForeignKey("job_sources.id"))
    status: Mapped[str] = mapped_column(String(24), server_default="running")
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    fetched_count: Mapped[int] = mapped_column(server_default=text("0"))
    changed_count: Mapped[int] = mapped_column(server_default=text("0"))
    error_code: Mapped[str | None] = mapped_column(Text)
    error_summary: Mapped[str | None] = mapped_column(Text)


class Job(Entity, Base):
    __tablename__ = "jobs"
    __table_args__ = (
        CheckConstraint(
            "(visibility = 'public' AND owner_user_id IS NULL AND source_id IS NOT NULL "
            "AND source_job_id IS NOT NULL) OR "
            "(visibility = 'private' AND owner_user_id IS NOT NULL "
            "AND source_id IS NULL AND source_job_id IS NULL)",
            name="ck_jobs_visibility_owner",
        ),
        CheckConstraint(
            "verification_status IN ('open_confirmed','closed_confirmed','unverified',"
            "'stale','suspected_removed')",
            name="ck_jobs_verification_status",
        ),
        CheckConstraint(
            "verification_status != 'open_confirmed' OR last_verified_at IS NOT NULL",
            name="ck_jobs_verified_time",
        ),
        Index(
            "uq_jobs_public_source_identity",
            "source_id",
            "source_job_id",
            unique=True,
            postgresql_where=text(
                "visibility='public' AND source_id IS NOT NULL AND source_job_id IS NOT NULL"
            ),
        ),
        Index(
            "ix_jobs_public_search",
            "job_category",
            "graduation_year",
            "last_verified_at",
            postgresql_where=text("visibility='public' AND is_listed"),
        ),
        Index(
            "ix_jobs_private_owner",
            "owner_user_id",
            "created_at",
            postgresql_where=text("visibility='private'"),
        ),
        Index(
            "ix_jobs_search_trgm",
            "search_text",
            postgresql_using="gin",
            postgresql_ops={"search_text": "gin_trgm_ops"},
        ),
        ForeignKeyConstraint(
            ["id", "current_snapshot_id"],
            ["job_snapshots.job_id", "job_snapshots.id"],
            name="fk_jobs_current_snapshot",
            use_alter=True,
        ),
    )

    company_id: Mapped[UUID | None] = mapped_column(ForeignKey("companies.id"))
    source_id: Mapped[UUID | None] = mapped_column(ForeignKey("job_sources.id"))
    source_job_id: Mapped[str | None] = mapped_column(Text)
    owner_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    visibility: Mapped[str] = mapped_column(String(12))
    country_code: Mapped[str | None] = mapped_column(String(2))
    title: Mapped[str] = mapped_column(Text)
    company_name: Mapped[str | None] = mapped_column(Text)
    description_summary: Mapped[str | None] = mapped_column(Text)
    source_url: Mapped[str | None] = mapped_column(Text)
    source_kind: Mapped[str] = mapped_column(String(24), server_default="source_page")
    recruitment_url: Mapped[str | None] = mapped_column(Text)
    location_text: Mapped[str | None] = mapped_column(Text)
    job_category: Mapped[str | None] = mapped_column(String(64))
    employment_type: Mapped[str | None] = mapped_column(String(32))
    graduation_year: Mapped[int | None]
    degree_requirement: Mapped[str | None] = mapped_column(String(32))
    min_experience_months: Mapped[int | None]
    salary_min: Mapped[Decimal | None] = mapped_column(Numeric(16, 2))
    salary_max: Mapped[Decimal | None] = mapped_column(Numeric(16, 2))
    salary_currency: Mapped[str | None] = mapped_column(String(3))
    salary_period: Mapped[str | None] = mapped_column(String(12))
    posted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    deadline_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    first_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    verification_status: Mapped[str] = mapped_column(String(24), server_default="unverified")
    is_listed: Mapped[bool] = mapped_column(server_default=text("true"))
    shared_with_members: Mapped[bool] = mapped_column(server_default=text("false"))
    member_shared_from_version: Mapped[int | None]
    moderation_hidden: Mapped[bool] = mapped_column(server_default=text("false"))
    current_snapshot_id: Mapped[UUID | None]
    skills: Mapped[list[str]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    search_text: Mapped[str] = mapped_column(Text, server_default="")


class JobSnapshot(Entity, Base):
    __tablename__ = "job_snapshots"
    __table_args__ = (
        UniqueConstraint("job_id", "version", name="uq_job_snapshot_version"),
        UniqueConstraint("job_id", "id", name="uq_job_snapshot_pair"),
        CheckConstraint("version > 0", name="ck_job_snapshot_version"),
    )

    job_id: Mapped[UUID] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"))
    version: Mapped[int]
    content_hash: Mapped[str] = mapped_column(String(64))
    source_url: Mapped[str | None] = mapped_column(Text)
    object_key: Mapped[str] = mapped_column(Text)
    original_mime_type: Mapped[str] = mapped_column(Text)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    source_published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    extracted_fields: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=EMPTY_OBJECT)
    fetch_metadata: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=EMPTY_OBJECT)
    parser_version: Mapped[str | None] = mapped_column(Text)


class JobImport(Entity, Base):
    __tablename__ = "job_imports"
    __table_args__ = (UniqueConstraint("user_id", "import_hash", name="uq_job_import_user_hash"),)

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    job_id: Mapped[UUID] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"))
    source_url: Mapped[str | None] = mapped_column(Text)
    input_type: Mapped[str] = mapped_column(String(16))
    import_hash: Mapped[str] = mapped_column(String(64))
    parse_status: Mapped[str] = mapped_column(String(24))
    imported_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class JobEvidence(Entity, Base):
    __tablename__ = "job_evidence"
    __table_args__ = (
        ForeignKeyConstraint(
            ["job_id", "snapshot_id"],
            ["job_snapshots.job_id", "job_snapshots.id"],
            ondelete="CASCADE",
        ),
        Index("ix_job_evidence_snapshot_field", "snapshot_id", "field_name"),
    )

    job_id: Mapped[UUID]
    snapshot_id: Mapped[UUID]
    field_name: Mapped[str] = mapped_column(String(100))
    source_excerpt: Mapped[str] = mapped_column(Text)
    char_start: Mapped[int | None]
    char_end: Mapped[int | None]
    source_url: Mapped[str | None] = mapped_column(Text)
    extraction_method: Mapped[str] = mapped_column(String(32))
    confidence: Mapped[Decimal | None] = mapped_column(Numeric(5, 4))
    review_status: Mapped[str] = mapped_column(String(24), server_default="pending")


class JobChangeEvent(Entity, Base):
    __tablename__ = "job_change_events"
    __table_args__ = (
        ForeignKeyConstraint(
            ["job_id", "old_snapshot_id"],
            ["job_snapshots.job_id", "job_snapshots.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["job_id", "new_snapshot_id"],
            ["job_snapshots.job_id", "job_snapshots.id"],
            ondelete="CASCADE",
        ),
        UniqueConstraint(
            "job_id", "change_type", "change_fingerprint", name="uq_job_change_fingerprint"
        ),
        Index("ix_job_changes_detected", "job_id", "detected_at"),
        Index(
            "ix_job_changes_pending_notices",
            "detected_at",
            "id",
            postgresql_where=text("notification_processed_at IS NULL"),
        ),
    )

    job_id: Mapped[UUID] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"))
    old_snapshot_id: Mapped[UUID | None]
    new_snapshot_id: Mapped[UUID | None]
    change_type: Mapped[str] = mapped_column(String(32))
    change_fingerprint: Mapped[str] = mapped_column(String(64))
    diff_summary: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=EMPTY_OBJECT)
    detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    notification_processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class JobEmbedding(Entity, Base):
    __tablename__ = "job_embeddings"
    __table_args__ = (
        ForeignKeyConstraint(
            ["job_id", "snapshot_id"],
            ["job_snapshots.job_id", "job_snapshots.id"],
            ondelete="CASCADE",
        ),
        UniqueConstraint(
            "snapshot_id", "embedding_model", "chunk_index", name="uq_job_embedding_chunk"
        ),
        Index("ix_job_embeddings_model_dimension", "embedding_model", "dimension"),
        CheckConstraint("dimension = vector_dims(embedding)", name="ck_job_embedding_dimension"),
    )

    job_id: Mapped[UUID]
    snapshot_id: Mapped[UUID]
    embedding_model: Mapped[str] = mapped_column(Text)
    dimension: Mapped[int]
    embedding: Mapped[list[float]] = mapped_column(Vector())
    chunk_index: Mapped[int]
    text_hash: Mapped[str] = mapped_column(String(64))


class SavedJobSearch(Entity, Base):
    __tablename__ = "saved_job_searches"
    __table_args__ = (UniqueConstraint("user_id", "name", name="uq_saved_job_search_user_name"),)

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(100))
    filters: Mapped[dict[str, Any]] = mapped_column(JSONB)
