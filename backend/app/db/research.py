from datetime import date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.engine import Base


class ResearchRun(Base):
    __tablename__ = "research_runs"
    __table_args__ = (
        UniqueConstraint("user_id", "idempotency_key", name="uq_research_run_idempotency"),
        UniqueConstraint("id", "user_id", name="uq_research_run_owner"),
        CheckConstraint(
            "status IN ('queued','running','awaiting_input','recovery_pending',"
            "'succeeded','failed','cancelled','budget_exceeded')",
            name="ck_research_run_status",
        ),
        Index("ix_research_runs_user_created", "user_id", "created_at", "id"),
        Index("ix_research_runs_recovery", "status", "lease_expires_at", "deadline_at"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    workflow: Mapped[str] = mapped_column(String(32))
    research_input: Mapped[dict | None] = mapped_column(JSONB)
    parent_run_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("research_runs.id", name="fk_research_retry_parent", ondelete="SET NULL")
    )
    tool_calls: Mapped[int] = mapped_column(default=0, server_default=text("0"))
    graph_version: Mapped[str] = mapped_column(String(40))
    request_id: Mapped[str] = mapped_column(String(64))
    traceparent: Mapped[str | None] = mapped_column(String(55))
    idempotency_key: Mapped[str | None] = mapped_column(String(128))
    status: Mapped[str] = mapped_column(String(24))
    generation: Mapped[int] = mapped_column(default=1, server_default=text("1"))
    next_event_seq: Mapped[int] = mapped_column(BigInteger, default=0, server_default=text("0"))
    locked_by: Mapped[str | None] = mapped_column(String(96))
    lease_token: Mapped[UUID | None]
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancel_requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    deadline_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    error_code: Mapped[str | None] = mapped_column(String(64))


class ResearchTask(Base):
    __tablename__ = "research_tasks"

    run_id: Mapped[UUID] = mapped_column(
        ForeignKey("research_runs.id", ondelete="CASCADE"), primary_key=True
    )
    task_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    status: Mapped[str] = mapped_column(String(24))
    attempt_count: Mapped[int] = mapped_column(default=0)
    result_summary: Mapped[dict | None] = mapped_column(JSONB)
    stage: Mapped[str | None] = mapped_column(String(24))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class RunEvent(Base):
    __tablename__ = "run_events"

    run_id: Mapped[UUID] = mapped_column(
        ForeignKey("research_runs.id", ondelete="CASCADE"), primary_key=True
    )
    seq: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    event_type: Mapped[str] = mapped_column(String(64))
    task_id: Mapped[str | None] = mapped_column(String(64))
    payload: Mapped[dict[str, object]] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ResearchReport(Base):
    __tablename__ = "research_reports"
    __table_args__ = (
        ForeignKeyConstraint(
            ("run_id", "user_id"), ("research_runs.id", "research_runs.user_id"), ondelete="CASCADE"
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    run_id: Mapped[UUID] = mapped_column(unique=True)
    user_id: Mapped[UUID]
    title: Mapped[str] = mapped_column(Text)
    summary: Mapped[str] = mapped_column(Text)
    report_body: Mapped[dict] = mapped_column(JSONB)
    snapshot_ids: Mapped[list[str]] = mapped_column(JSONB)
    profile_version: Mapped[int | None]
    model_id: Mapped[str | None] = mapped_column(Text)
    prompt_version: Mapped[str] = mapped_column(Text)
    graph_version: Mapped[str] = mapped_column(Text)
    generated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class ReportClaim(Base):
    __tablename__ = "report_claims"
    __table_args__ = (UniqueConstraint("report_id", "claim_key", name="uq_report_claim_key"),)

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    report_id: Mapped[UUID] = mapped_column(ForeignKey("research_reports.id", ondelete="CASCADE"))
    claim_key: Mapped[str] = mapped_column(String(128))
    claim_text: Mapped[str] = mapped_column(Text)
    claim_kind: Mapped[str] = mapped_column(String(32))
    uncertainty: Mapped[str | None] = mapped_column(Text)
    validation_status: Mapped[str] = mapped_column(String(24))


class ClaimEvidence(Base):
    __tablename__ = "claim_evidence"

    claim_id: Mapped[UUID] = mapped_column(
        ForeignKey("report_claims.id", ondelete="CASCADE"), primary_key=True
    )
    evidence_id: Mapped[UUID] = mapped_column(
        ForeignKey("job_evidence.id", ondelete="CASCADE"), primary_key=True
    )
    relation_type: Mapped[str] = mapped_column(String(24))


class QuotaReservation(Base):
    __tablename__ = "quota_reservations"
    __table_args__ = (
        ForeignKeyConstraint(
            ("run_id", "user_id"), ("research_runs.id", "research_runs.user_id"), ondelete="CASCADE"
        ),
        UniqueConstraint("run_id", "quota_type", name="uq_run_quota"),
        Index("ix_quota_owner_day", "user_id", "quota_day", "quota_type"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID]
    run_id: Mapped[UUID]
    quota_type: Mapped[str] = mapped_column(String(32))
    quota_day: Mapped[date]
    reserved_amount: Mapped[Decimal] = mapped_column(Numeric(18, 8))
    settled_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 8))
    status: Mapped[str] = mapped_column(String(24))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ModelUsage(Base):
    __tablename__ = "model_usage"
    __table_args__ = (
        ForeignKeyConstraint(
            ("run_id", "user_id"), ("research_runs.id", "research_runs.user_id"), ondelete="CASCADE"
        ),
        Index("ix_model_usage_day", "quota_day", "user_id"),
        Index("ix_model_usage_run", "run_id"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID]
    run_id: Mapped[UUID]
    task_id: Mapped[str] = mapped_column(String(64))
    provider: Mapped[str] = mapped_column(String(40))
    model_id: Mapped[str] = mapped_column(String(120))
    request_key: Mapped[str] = mapped_column(String(160), unique=True)
    provider_request_id: Mapped[str | None] = mapped_column(String(128))
    quota_day: Mapped[date]
    prompt_tokens: Mapped[int | None] = mapped_column(BigInteger)
    completion_tokens: Mapped[int | None] = mapped_column(BigInteger)
    reserved_tokens: Mapped[int] = mapped_column(BigInteger)
    reserved_cost: Mapped[Decimal] = mapped_column(Numeric(18, 8))
    estimated_cost: Mapped[Decimal | None] = mapped_column(Numeric(18, 8))
    status: Mapped[str] = mapped_column(String(24))
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class EnqueueOutbox(Base):
    __tablename__ = "enqueue_outbox"
    __table_args__ = (
        UniqueConstraint("aggregate_id", "generation", name="uq_outbox_run_generation"),
        Index("ix_outbox_dispatch", "status", "available_at"),
    )

    event_key: Mapped[str] = mapped_column(String(128), primary_key=True)
    aggregate_id: Mapped[UUID] = mapped_column(ForeignKey("research_runs.id", ondelete="CASCADE"))
    generation: Mapped[int]
    queue_name: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16))
    attempt_count: Mapped[int] = mapped_column(default=0)
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(String(64))
    dispatch_token: Mapped[UUID | None]
