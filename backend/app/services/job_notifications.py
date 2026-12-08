from datetime import UTC, datetime, time, timedelta, timezone
from uuid import UUID

from sqlalchemy import case, func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.api.job_action_contracts import (
    CreateSubscription,
    Inbox,
    Notice,
    SubscriptionItem,
    UpdateSubscription,
)
from app.api.research_contracts import SnapshotRef
from app.db.job_actions import JobNotification, JobSubscription
from app.db.jobs import Job, JobChangeEvent, JobSnapshot
from app.domain.accounts import AccountError
from app.domain.jobs import SKILL_PATTERNS, safe_display_url, searchable
from app.repositories import jobs
from app.services import job_actions, research_materials
from app.services.admin import count_event

SUPPORTED = (
    "new",
    "updated",
    "content_changed",
    "closed_confirmed",
    "reopened",
    "removed_suspected",
)
CHINA_TIME = timezone(timedelta(hours=8))


def _owned(db: Session, owner: UUID, identifier: UUID, *, lock: bool = False) -> JobSubscription:
    query = select(JobSubscription).where(
        JobSubscription.user_id == owner, JobSubscription.id == identifier
    )
    row = db.scalar(query.with_for_update() if lock else query)
    if not row:
        raise AccountError(404, "SUBSCRIPTION_NOT_FOUND", "找不到该订阅。")
    return row


def _item(db: Session, owner: UUID, row: JobSubscription) -> SubscriptionItem:
    source = None
    if row.target_job_id:
        job = jobs.visible_job(db, row.target_job_id, owner)
        if job:
            sources = research_materials.sources(
                db, owner, "all", [SnapshotRef(job_id=job.id, snapshot_id=job.current_snapshot_id)]
            )
            source = sources[0] if sources else None
    return SubscriptionItem(
        id=row.id,
        target_job_id=row.target_job_id,
        name=row.name,
        enabled=row.enabled,
        frequency=row.frequency,
        created_at=row.created_at,
        job=source,
        **row.filter_json,
    )


def subscriptions(db: Session, owner: UUID) -> list[SubscriptionItem]:
    return [
        _item(db, owner, row)
        for row in db.scalars(
            select(JobSubscription)
            .where(JobSubscription.user_id == owner)
            .order_by(JobSubscription.created_at.desc(), JobSubscription.id)
            .limit(100)
        )
    ]


def add(db: Session, owner: UUID, body: CreateSubscription) -> SubscriptionItem:
    if body.target_job_id:
        job = job_actions.require_job(db, owner, body.target_job_id)
        if not job_actions.can_subscribe(job):
            raise AccountError(422, "JOB_NOT_SUBSCRIBABLE", "该岗位暂无可订阅的核验记录。")
    filters = body.model_dump(include={"company", "city", "category", "skill"}, exclude_none=True)
    if term := filters.get("skill"):
        filters["skill"] = next(
            (
                name
                for name, pattern in SKILL_PATTERNS.items()
                if pattern.fullmatch(searchable(term))
            ),
            term,
        )
    statement = insert(JobSubscription).values(
        user_id=owner,
        target_job_id=body.target_job_id,
        name=body.name,
        filter_json=filters,
        frequency=body.frequency,
        active_since=datetime.now(UTC),
        enabled=True,
    )
    if body.target_job_id:
        statement = statement.on_conflict_do_update(
            constraint="uq_subscriptions_user_target",
            set_={
                "enabled": True,
                "active_since": case(
                    (JobSubscription.enabled, JobSubscription.active_since),
                    else_=statement.excluded.active_since,
                ),
            },
        )
    row = db.scalars(statement.returning(JobSubscription)).one()
    return _item(db, owner, row)


def edit(db: Session, owner: UUID, identifier: UUID, body: UpdateSubscription) -> SubscriptionItem:
    row = _owned(db, owner, identifier, lock=True)
    if body.enabled is not None:
        if body.enabled and not row.enabled:
            row.active_since = datetime.now(UTC)
        row.enabled = body.enabled
    if body.frequency:
        row.frequency = body.frequency
    return _item(db, owner, row)


def remove(db: Session, owner: UUID, identifier: UUID) -> None:
    row = _owned(db, owner, identifier, lock=True)
    db.delete(row)


def _match(filters: dict, values: dict) -> bool:
    fields = {"company": "company_name", "city": "location_text", "category": "job_category"}
    return all(
        (searchable(term) in {searchable(skill) for skill in values.get("skills") or []})
        if key == "skill"
        else (searchable(term) in searchable(values.get(fields[key]) or ""))
        for key, term in filters.items()
    )


def _availability(detected: datetime, frequency: str) -> datetime:
    if frequency == "instant":
        return detected
    local = detected.astimezone(CHINA_TIME)
    morning = datetime.combine(local.date(), time(hour=9), tzinfo=CHINA_TIME)
    return morning if local < morning else morning + timedelta(days=1)


def publish(db: Session, limit: int = 80) -> int:
    """Consume committed change events under row locks shared by all schedulers."""
    now = datetime.now(UTC)
    with db.begin():
        events = list(
            db.scalars(
                select(JobChangeEvent)
                .where(JobChangeEvent.notification_processed_at.is_(None))
                .order_by(JobChangeEvent.detected_at, JobChangeEvent.id)
                .limit(limit)
                .with_for_update(skip_locked=True)
            )
        )
        for event in events:
            event.notification_processed_at = now
            if event.change_type not in SUPPORTED or not event.new_snapshot_id:
                continue
            job = db.scalar(jobs.visible_jobs(None, "public").where(Job.id == event.job_id))
            if not job or not job.last_verified_at:
                continue
            snapshot = jobs.get_snapshot(db, job.id, event.new_snapshot_id)
            if not snapshot or not safe_display_url(snapshot.source_url):
                continue
            candidates = db.scalars(
                select(JobSubscription)
                .where(
                    JobSubscription.enabled,
                    JobSubscription.active_since <= event.detected_at,
                    or_(
                        JobSubscription.target_job_id == job.id,
                        JobSubscription.target_job_id.is_(None),
                    ),
                )
                .order_by(JobSubscription.id)
                .with_for_update()
            )
            winners: dict[UUID, tuple[UUID, datetime]] = {}
            for subscription in candidates:
                if subscription.target_job_id is None and not _match(
                    subscription.filter_json, snapshot.extracted_fields
                ):
                    continue
                available = _availability(event.detected_at, subscription.frequency)
                previous = winners.get(subscription.user_id)
                if previous is None or available < previous[1]:
                    winners[subscription.user_id] = (subscription.id, available)
            if winners:
                db.execute(
                    insert(JobNotification)
                    .values(
                        [
                            {
                                "user_id": user,
                                "subscription_id": item[0],
                                "available_at": item[1],
                                "job_change_event_id": event.id,
                            }
                            for user, item in winners.items()
                        ]
                    )
                    .on_conflict_do_nothing(constraint="uq_notification_user_change")
                )
    return len(events)


def _visible_notices(owner: UUID, now: datetime):
    visible = jobs.visible_jobs(owner, "public").with_only_columns(Job.id)
    return (
        select(JobNotification.id)
        .join(JobChangeEvent, JobChangeEvent.id == JobNotification.job_change_event_id)
        .where(
            JobNotification.user_id == owner,
            JobNotification.available_at <= now,
            JobChangeEvent.job_id.in_(visible),
        )
    )


def inbox(db: Session, owner: UUID, limit: int, unread_only: bool, offset: int = 0) -> Inbox:
    visible = _visible_notices(owner, datetime.now(UTC))
    unread = (
        db.scalar(
            select(func.count()).select_from(
                visible.where(JobNotification.read_at.is_(None)).subquery()
            )
        )
        or 0
    )
    if unread_only:
        visible = visible.where(JobNotification.read_at.is_(None))
    records = db.execute(
        select(JobNotification, JobChangeEvent, JobSnapshot)
        .join(JobChangeEvent, JobChangeEvent.id == JobNotification.job_change_event_id)
        .join(JobSnapshot, JobSnapshot.id == JobChangeEvent.new_snapshot_id)
        .where(JobNotification.id.in_(visible))
        .order_by(
            JobNotification.available_at.desc(),
            JobChangeEvent.detected_at.desc(),
            JobNotification.id,
        )
        .limit(limit)
        .offset(offset)
    )
    results = []
    for notification, event, snapshot in records:
        source_url = safe_display_url(snapshot.source_url)
        if source_url:
            results.append(
                Notice(
                    id=notification.id,
                    job_id=event.job_id,
                    snapshot_id=snapshot.id,
                    title=snapshot.extracted_fields.get("title") or "岗位更新",
                    company=snapshot.extracted_fields.get("company_name"),
                    source_url=source_url,
                    change_type=event.change_type,
                    detected_at=event.detected_at,
                    available_at=notification.available_at,
                    read_at=notification.read_at,
                    changed_fields=list(event.diff_summary),
                )
            )
    return Inbox(items=results, unread_count=unread)


def mark_read(db: Session, owner: UUID, identifier: UUID, read: bool) -> None:
    now = datetime.now(UTC)
    row = db.scalar(
        select(JobNotification)
        .where(
            JobNotification.id == identifier, JobNotification.id.in_(_visible_notices(owner, now))
        )
        .with_for_update()
    )
    if not row:
        raise AccountError(404, "NOTIFICATION_NOT_FOUND", "找不到该通知。")
    if read and row.read_at is None:
        count_event(db, "notification_marked_read")
    row.read_at = (row.read_at or now) if read else None
    db.flush()
