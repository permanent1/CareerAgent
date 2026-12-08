from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.admin_contracts import EditManagedUser, ManagedUser, ManagedUserPage
from app.domain.accounts import DEV_ADMIN_EMAIL, AccountError
from app.repositories import users
from app.repositories.accounts import revoke_sessions
from app.services.accounts import passwords
from app.services.admin import audit


def list_users(db: Session, q: str, page: int, page_size: int) -> ManagedUserPage:
    with db.begin():
        rows, total = users.list_users(db, q, page, page_size)
        return ManagedUserPage(
            items=[ManagedUser.model_validate(row) for row in rows],
            total=total,
            page=page,
            page_size=page_size,
        )


def edit_user(
    db: Session, actor: UUID, target: UUID, request_id: str, body: EditManagedUser
) -> ManagedUser:
    try:
        with db.begin():
            users.lock_administration(db)
            operator = users.lock_user(db, actor)
            if (
                not operator
                or operator.role != "admin"
                or operator.status != "active"
                or operator.deleted_at
            ):
                raise AccountError(403, "ADMIN_REQUIRED", "需要管理员权限。")
            user = users.lock_user(db, target)
            if not user or user.deleted_at:
                raise AccountError(404, "USER_NOT_FOUND", "找不到该用户。")
            if user.status == "deletion_pending":
                raise AccountError(
                    409, "USER_DELETION_PENDING", "该用户正在删除个人数据，不能修改。"
                )
            if user.updated_at != body.expected_updated_at:
                raise AccountError(409, "USER_VERSION_CONFLICT", "用户资料已被修改，请刷新后重试。")
            role, status = body.role or user.role, body.status or user.status
            if role != "admin" or status != "active":
                if target == actor:
                    raise AccountError(
                        409, "SELF_LOCKOUT", "不能移除自己的管理员权限或停用自己的账户。"
                    )
                if (
                    user.role == "admin"
                    and user.status == "active"
                    and users.active_admin_count(db) <= 1
                ):
                    raise AccountError(409, "LAST_ADMIN", "至少需要保留一名可登录的管理员。")
            username = body.username if "username" in body.model_fields_set else user.username
            if not username and not user.email:
                raise AccountError(400, "USERNAME_REQUIRED", "该账号没有邮箱，必须保留用户名。")
            usable_email = (
                user.email
                and user.email_verified_at is not None
                and user.email.lower() != DEV_ADMIN_EMAIL
            )
            if (
                not username
                and not usable_email
                and (user.username is not None or (role == "admin" and status == "active"))
            ):
                raise AccountError(
                    400, "LOGIN_IDENTITY_REQUIRED", "必须保留用户名或已验证的可登录邮箱。"
                )
            if username and username.lower() == "admin" and role != "admin":
                raise AccountError(409, "RESERVED_USERNAME", "admin 用户名仅限管理员使用。")
            before = {"username": user.username, "role": user.role, "status": user.status}
            changed = (username, role, status) != (
                user.username,
                user.role,
                user.status,
            ) or body.password is not None
            if changed:
                user.username, user.role, user.status = username, role, status
                if body.password is not None:
                    user.password_hash = passwords.hash(body.password)
                user.updated_at = datetime.now(UTC)
                revoke_sessions(db, target, datetime.now(UTC))
                audit(
                    db,
                    actor,
                    request_id,
                    "user.edit",
                    "user",
                    target,
                    body.reason,
                    before,
                    {
                        "username": username,
                        "role": role,
                        "status": status,
                        "password_changed": body.password is not None,
                    },
                )
                db.flush()
            return ManagedUser.model_validate(user)
    except IntegrityError as exc:
        if getattr(exc.orig, "sqlstate", None) != "23505":
            raise
        raise AccountError(409, "USERNAME_TAKEN", "该用户名已被使用，请更换用户名。") from None
