from uuid import UUID

from sqlalchemy import func, or_, select, text
from sqlalchemy.orm import Session

from app.db.accounts import User


def list_users(db: Session, q: str, page: int, page_size: int) -> tuple[list[User], int]:
    criteria = [User.deleted_at.is_(None)]
    if q:
        term = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        criteria.append(
            or_(User.username.ilike(term, escape="\\"), User.email.ilike(term, escape="\\"))
        )
    total = db.scalar(select(func.count()).select_from(User).where(*criteria)) or 0
    rows = list(
        db.scalars(
            select(User)
            .where(*criteria)
            .order_by(User.created_at.desc(), User.id)
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    )
    return rows, total


def lock_administration(db: Session) -> None:
    db.execute(
        text(
            "SELECT pg_advisory_xact_lock(hashtextextended('careeragent:user-administration', 611))"
        )
    )


def lock_user(db: Session, identifier: UUID) -> User | None:
    return db.scalar(select(User).where(User.id == identifier).with_for_update())


def active_admin_count(db: Session) -> int:
    return (
        db.scalar(
            select(func.count())
            .select_from(User)
            .where(
                User.role == "admin",
                User.status == "active",
                User.deleted_at.is_(None),
                or_(User.username.is_not(None), User.email_verified_at.is_not(None)),
            )
        )
        or 0
    )
