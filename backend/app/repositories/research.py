from datetime import datetime
from uuid import UUID

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from app.db.research import EnqueueOutbox, ResearchRun, RunEvent


def owned(db: Session, owner: UUID, run_id: UUID, *, lock: bool = False) -> ResearchRun | None:
    query = select(ResearchRun).where(ResearchRun.user_id == owner, ResearchRun.id == run_id)
    return db.scalar(query.with_for_update() if lock else query)


def locked(db: Session, run_id: UUID) -> ResearchRun | None:
    return db.scalar(select(ResearchRun).where(ResearchRun.id == run_id).with_for_update())


def recoverable(db: Session, now: datetime) -> list[ResearchRun]:
    return list(
        db.scalars(
            select(ResearchRun)
            .where(
                or_(
                    and_(
                        ResearchRun.status.in_(("queued", "running")),
                        ResearchRun.deadline_at <= now,
                    ),
                    and_(ResearchRun.status == "running", ResearchRun.lease_expires_at <= now),
                )
            )
            .order_by(ResearchRun.deadline_at, ResearchRun.id)
            .limit(32)
            .with_for_update(skip_locked=True)
        )
    )


def dispatchable(db: Session, now: datetime):
    return list(
        db.execute(
            select(EnqueueOutbox, ResearchRun.request_id, ResearchRun.traceparent)
            .join(ResearchRun, ResearchRun.id == EnqueueOutbox.aggregate_id)
            .where(
                ResearchRun.status == "queued",
                ResearchRun.cancel_requested_at.is_(None),
                ResearchRun.generation == EnqueueOutbox.generation,
                ResearchRun.deadline_at > now,
                EnqueueOutbox.status.in_(("pending", "processing", "delivered")),
                EnqueueOutbox.available_at <= now,
            )
            .order_by(EnqueueOutbox.available_at, EnqueueOutbox.event_key)
            .limit(16)
            .with_for_update(of=EnqueueOutbox, skip_locked=True)
        )
    )


def replay(db: Session, run: ResearchRun, after: int) -> list[RunEvent]:
    return list(
        db.scalars(
            select(RunEvent)
            .where(
                RunEvent.run_id == run.id, RunEvent.seq > after, RunEvent.seq <= run.next_event_seq
            )
            .order_by(RunEvent.seq)
            .limit(64)
        )
    )
