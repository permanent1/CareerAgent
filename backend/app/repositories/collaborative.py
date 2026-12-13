from datetime import datetime
from uuid import UUID

from sqlalchemy import Float, and_, case, cast, func, literal, or_, select, true, union_all

from app.db.accounts import Profile, User
from app.db.job_actions import Application, ApplicationEvent, SavedJob
from app.db.jobs import Job
from app.domain.collaborative import (
    APPLICATION_WEIGHTS,
    HISTORY_LIMIT,
    HISTORY_WINDOW,
    MIN_PEERS,
    NEIGHBOR_LIMIT,
    SAVE_WEIGHT,
)
from app.repositories.jobs import visible_jobs


def consenting_users():
    return (
        select(User.id)
        .join(Profile, Profile.user_id == User.id)
        .where(
            User.status == "active",
            User.deleted_at.is_(None),
            Profile.personalized_matching.is_(True),
            Profile.collaborative_recommendations.is_(True),
        )
    )


def shared_catalogue(at: datetime):
    public = visible_jobs(None, "public").with_only_columns(Job.id)
    return select(Job.id).where(
        Job.is_listed.is_(True),
        Job.moderation_hidden.is_(False),
        Job.current_snapshot_id.is_not(None),
        Job.first_seen_at <= at,
        or_(
            Job.id.in_(public),
            and_(Job.shared_with_members.is_(True), Job.member_shared_from_version.is_not(None)),
        ),
    )


def positive_interactions(
    catalogue, after: datetime, through: datetime, *, user=None, targets=None
):
    """Return narrow selections of eligible positive events with an explicit time boundary."""
    latest_stage = (
        select(ApplicationEvent.to_stage, ApplicationEvent.changed_at)
        .where(
            ApplicationEvent.application_id == Application.id,
            ApplicationEvent.changed_at <= through,
        )
        .order_by(ApplicationEvent.seq.desc())
        .limit(1)
        .correlate(Application)
        .lateral()
    )
    # Existing records without an event can be attributed only when their last update is in view.
    stage = func.coalesce(
        latest_stage.c.to_stage, case((Application.updated_at <= through, Application.stage))
    )
    app_time = func.coalesce(latest_stage.c.changed_at, Application.created_at)
    saved = select(
        SavedJob.user_id,
        SavedJob.job_id,
        literal(SAVE_WEIGHT).label("weight"),
        SavedJob.created_at.label("interacted_at"),
    ).where(
        SavedJob.job_id.in_(catalogue),
        SavedJob.created_at > after,
        SavedJob.created_at <= through,
    )
    applied = (
        select(
            Application.user_id,
            Application.job_id,
            case(APPLICATION_WEIGHTS, value=stage).label("weight"),
            app_time.label("interacted_at"),
        )
        .outerjoin(latest_stage, true())
        .where(
            Application.job_id.is_not(None),
            Application.job_id.in_(catalogue),
            Application.is_archived.is_(False),
            Application.created_at <= through,
            stage.in_(APPLICATION_WEIGHTS),
            app_time > after,
            app_time <= through,
        )
    )
    if user is not None:
        saved = saved.where(SavedJob.user_id == user).correlate_except(SavedJob)
        applied = applied.where(Application.user_id == user).correlate_except(
            Application, latest_stage
        )
    if targets is not None:
        saved = saved.where(SavedJob.job_id.in_(targets))
        applied = applied.where(Application.job_id.in_(targets))
    return union_all(saved, applied)


def _user_history(user, catalogue, at: datetime):
    events = positive_interactions(catalogue, at - HISTORY_WINDOW, at, user=user).subquery()
    latest = func.max(events.c.interacted_at)
    return (
        select(events.c.job_id, func.max(events.c.weight).label("weight"))
        .group_by(events.c.job_id)
        .order_by(latest.desc(), events.c.job_id)
        .limit(HISTORY_LIMIT)
    )


def user_history(owner: UUID, at: datetime):
    catalogue = shared_catalogue(at)
    return _user_history(owner, catalogue, at).where(
        consenting_users().where(User.id == owner).exists()
    )


def _histories(owner: UUID, catalogue, targets, at: datetime, name: str):
    events = positive_interactions(catalogue, at - HISTORY_WINDOW, at, targets=targets).subquery()
    users = (
        consenting_users()
        .where(User.id != owner, User.id.in_(select(events.c.user_id)))
        .cte(f"{name}_users")
    )
    history = _user_history(users.c.id, catalogue, at).lateral()
    return (
        select(users.c.id.label("user_id"), history.c.job_id, history.c.weight)
        .select_from(users.join(history, true()))
        .cte(name)
    )


def itemcf_scores(owner: UUID, at: datetime):
    """Produce only job IDs and predictions, using seed-local sparse pairs and exact norms."""
    catalogue = shared_catalogue(at)
    seeds = user_history(owner, at).cte("collaborative_seeds")
    seed_ids = select(seeds.c.job_id)
    histories = _histories(owner, catalogue, seed_ids, at, "seed_histories")
    co_seeds = (
        select(histories.c.user_id, histories.c.job_id, histories.c.weight)
        .where(histories.c.job_id.in_(seed_ids))
        .cte("co_seeds")
    )
    dots = (
        select(
            co_seeds.c.job_id.label("seed_id"),
            histories.c.job_id,
            func.sum(co_seeds.c.weight * histories.c.weight).label("dot"),
        )
        .join(histories, histories.c.user_id == co_seeds.c.user_id)
        .where(histories.c.job_id.not_in(seed_ids))
        .group_by(co_seeds.c.job_id, histories.c.job_id)
        .having(func.count() >= MIN_PEERS)
        .cte("qualified_pairs")
    )
    target_ids = select(dots.c.job_id)
    target_histories = _histories(owner, catalogue, target_ids, at, "target_histories")
    seed_norms = _norms(co_seeds, seed_ids)
    target_norms = _norms(target_histories, target_ids)
    cosine = dots.c.dot / (seed_norms.c.norm * target_norms.c.norm)
    neighbors = (
        select(
            dots.c.job_id,
            cosine.label("similarity"),
            seeds.c.weight,
            func.row_number()
            .over(partition_by=dots.c.seed_id, order_by=(cosine.desc(), dots.c.job_id))
            .label("neighbor_position"),
        )
        .join(seed_norms, seed_norms.c.job_id == dots.c.seed_id)
        .join(target_norms, target_norms.c.job_id == dots.c.job_id)
        .join(seeds, seeds.c.job_id == dots.c.seed_id)
        .subquery()
    )
    total_seed_weight = select(cast(func.sum(seeds.c.weight), Float)).scalar_subquery()
    prediction = func.sum(neighbors.c.similarity * neighbors.c.weight) / total_seed_weight
    return (
        select(neighbors.c.job_id, func.least(1.0, prediction).label("prediction"))
        .where(neighbors.c.neighbor_position <= NEIGHBOR_LIMIT)
        .group_by(neighbors.c.job_id)
        .subquery("itemcf_scores")
    )


def _norms(histories, targets):
    return (
        select(
            histories.c.job_id,
            func.sqrt(func.sum(histories.c.weight * histories.c.weight)).label("norm"),
        )
        .where(histories.c.job_id.in_(targets))
        .group_by(histories.c.job_id)
        .subquery()
    )
