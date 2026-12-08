from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import case, delete, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.db.accounts import ActionToken, AuthRateLimit, AuthSession, ConsentRecord, Profile, User
from app.domain.accounts import DEV_ADMIN_EMAIL, RESUME_CONSENT, ActionPurpose, Principal


def increment_rate_limit(
    db: Session, *, action: str, subject_hash: str, now: datetime, interval: timedelta
) -> int:
    expired = AuthRateLimit.expires_at <= now
    deadline = now + interval
    statement = insert(AuthRateLimit).values(
        action=action, subject_hash=subject_hash, attempts=1, expires_at=deadline
    )
    return db.execute(
        statement.on_conflict_do_update(
            index_elements=[AuthRateLimit.action, AuthRateLimit.subject_hash],
            set_={
                "attempts": case((expired, 1), else_=AuthRateLimit.attempts + 1),
                "expires_at": case((expired, deadline), else_=AuthRateLimit.expires_at),
            },
        ).returning(AuthRateLimit.attempts)
    ).scalar_one()


def prune_expired_rate_limits(db: Session, now: datetime) -> None:
    keys = (
        select(AuthRateLimit.action, AuthRateLimit.subject_hash)
        .where(AuthRateLimit.expires_at <= now)
        .order_by(AuthRateLimit.expires_at)
        .limit(100)
        .with_for_update(skip_locked=True)
        .cte("expired_rate_limits")
    )
    db.execute(
        delete(AuthRateLimit).where(
            AuthRateLimit.action == keys.c.action,
            AuthRateLimit.subject_hash == keys.c.subject_hash,
        )
    )


def lock_user_by_email(db: Session, email: str) -> User | None:
    return db.scalar(select(User).where(User.email == email).with_for_update())


def lock_user_by_login(db: Session, identifier: str) -> User | None:
    column = User.email if "@" in identifier else User.username
    return db.scalar(select(User).where(column == identifier).with_for_update())


def register_email(db: Session, email: str, password_hash: str) -> User:
    db.execute(
        insert(User)
        .values(email=email, password_hash=password_hash)
        .on_conflict_do_nothing(index_elements=[User.email])
    )
    return db.scalars(select(User).where(User.email == email).with_for_update()).one()


def create_local_admin(db: Session, password_hash: str, now: datetime) -> User | None:
    return db.scalar(
        insert(User)
        .values(
            email=DEV_ADMIN_EMAIL, password_hash=password_hash, role="admin", email_verified_at=now
        )
        .on_conflict_do_nothing(index_elements=[User.email])
        .returning(User)
    )


def get_principal(db: Session, token_hash: str, now: datetime) -> Principal | None:
    row = db.execute(
        select(User.id, User.email, User.role, AuthSession.id, User.username)
        .join(AuthSession, AuthSession.user_id == User.id)
        .where(
            AuthSession.session_token_hash == token_hash,
            AuthSession.revoked_at.is_(None),
            AuthSession.expires_at > now,
            User.status == "active",
            User.deleted_at.is_(None),
            or_(User.username.is_not(None), User.email_verified_at.is_not(None)),
        )
    ).one_or_none()
    return Principal(*row) if row else None


def revoke_sessions(
    db: Session, user_id: UUID, now: datetime, session_id: UUID | None = None
) -> None:
    statement = update(AuthSession).where(
        AuthSession.user_id == user_id, AuthSession.revoked_at.is_(None)
    )
    if session_id is not None:
        statement = statement.where(AuthSession.id == session_id)
    db.execute(statement.values(revoked_at=now))


def consume_token(
    db: Session, purpose: ActionPurpose, token_hash: str, now: datetime
) -> User | None:
    eligible = (
        ActionToken.purpose == purpose,
        ActionToken.token_hash == token_hash,
        ActionToken.used_at.is_(None),
        ActionToken.expires_at > now,
    )
    user_id = db.scalar(select(ActionToken.user_id).where(*eligible))
    if user_id is None:
        return None
    user = db.scalar(
        select(User)
        .where(User.id == user_id, User.status == "active", User.deleted_at.is_(None))
        .with_for_update()
    )
    if user is None:
        return None
    consumed = db.scalar(
        update(ActionToken).where(*eligible).values(used_at=now).returning(ActionToken.id)
    )
    if consumed is None:
        return None
    db.execute(
        update(ActionToken)
        .where(
            ActionToken.user_id == user.id,
            ActionToken.purpose == purpose,
            ActionToken.used_at.is_(None),
        )
        .values(used_at=now)
    )
    return user


def get_profile(db: Session, user_id: UUID, *, lock: bool = False) -> Profile | None:
    statement = select(Profile).where(Profile.user_id == user_id)
    return db.scalar(statement.with_for_update() if lock else statement)


def get_resume_consent(db: Session, user_id: UUID) -> ConsentRecord | None:
    return db.scalar(
        select(ConsentRecord)
        .where(ConsentRecord.user_id == user_id, ConsentRecord.consent_type == RESUME_CONSENT)
        .order_by(ConsentRecord.recorded_at.desc())
        .limit(1)
    )
