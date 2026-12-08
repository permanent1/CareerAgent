import hashlib
import hmac
from datetime import UTC, datetime, timedelta
from secrets import token_urlsafe
from typing import NamedTuple

from pwdlib import PasswordHash
from pwdlib.exceptions import UnknownHashError
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.db.accounts import ActionToken, AuthSession, Profile, RegistrationGrant, User
from app.domain.accounts import DEV_ADMIN_EMAIL, AccountError, ActionPurpose, Principal
from app.repositories import accounts as repo

passwords = PasswordHash.recommended()
DUMMY_HASH = passwords.hash(token_urlsafe(32))


class LoginResult(NamedTuple):
    principal: Principal
    session_token: str


def digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def csrf_token(raw_session: str) -> str:
    return hmac.new(raw_session.encode("ascii"), b"careeragent:csrf:v1", "sha256").hexdigest()


def registration_access(db: Session, settings: Settings, passphrase: str, client: str) -> str:
    configured = settings.registration_passphrase_hash
    if configured is None:
        raise AccountError(503, "REGISTRATION_UNAVAILABLE", "注册暂未开放，请联系管理员。")
    require_rate_limit(db, "registration_access", client, 8)
    try:
        valid = passwords.verify(passphrase, configured.get_secret_value())
    except (UnknownHashError, ValueError):
        raise AccountError(
            503, "REGISTRATION_UNAVAILABLE", "注册暂未开放，请联系管理员。"
        ) from None
    if not valid:
        raise AccountError(403, "INVALID_REGISTRATION_PASSPHRASE", "注册口令不正确。")
    token = token_urlsafe(32)
    now = datetime.now(UTC)
    with db.begin():
        db.execute(delete(RegistrationGrant).where(RegistrationGrant.expires_at <= now))
        db.add(RegistrationGrant(token_hash=digest(token), expires_at=now + timedelta(minutes=10)))
    return token


def register_username(db: Session, username: str, password: str, token: str) -> None:
    now = datetime.now(UTC)
    try:
        with db.begin():
            grant = db.scalar(
                select(RegistrationGrant)
                .where(
                    RegistrationGrant.token_hash == digest(token),
                    RegistrationGrant.used_at.is_(None),
                    RegistrationGrant.expires_at > now,
                )
                .with_for_update()
            )
            if grant is None:
                raise AccountError(
                    403, "INVALID_REGISTRATION_TOKEN", "请先验证注册口令，验证有效期为 10 分钟。"
                )
            user = User(username=username, email=None, password_hash=passwords.hash(password))
            db.add(user)
            db.flush()
            db.add(Profile(user_id=user.id, display_name=username))
            grant.used_at = now
    except IntegrityError as exc:
        if getattr(exc.orig, "sqlstate", None) != "23505":
            raise
        raise AccountError(409, "USERNAME_TAKEN", "该用户名已被使用，请更换用户名。") from None


def require_rate_limit(db: Session, action: str, subject: str, attempts: int) -> None:
    now = datetime.now(UTC)
    with db.begin():
        total = repo.increment_rate_limit(
            db,
            action=action,
            subject_hash=digest("global"),
            now=now,
            interval=timedelta(minutes=1),
        )
        count = attempts + 1
        if total <= 180:
            count = repo.increment_rate_limit(
                db,
                action=action,
                subject_hash=digest("subject:" + subject),
                now=now,
                interval=timedelta(minutes=15),
            )
            if total == 1:
                repo.prune_expired_rate_limits(db, now)
    if count > attempts:
        raise AccountError(429, "RATE_LIMITED", "操作过于频繁，请稍后重试。")


def request_action(
    db: Session, settings: Settings, email: str, purpose: ActionPurpose
) -> tuple[str, str, str] | None:
    if email.lower() == DEV_ADMIN_EMAIL:
        return None
    if not settings.smtp_host:
        raise AccountError(503, "EMAIL_UNAVAILABLE", "邮件服务暂不可用。")
    require_rate_limit(db, purpose, email.lower(), 3)
    now = datetime.now(UTC)
    with db.begin():
        if purpose == "email_verify":
            user = repo.register_email(db, email, DUMMY_HASH)
            eligible = user.email_verified_at is None
        else:
            user = repo.lock_user_by_email(db, email)
            eligible = user is not None and user.email_verified_at is not None
        if not eligible or user is None or user.status != "active" or user.deleted_at is not None:
            return None

        token = token_urlsafe(32)
        lifetime = timedelta(hours=24) if purpose == "email_verify" else timedelta(minutes=30)
        db.add(
            ActionToken(
                user_id=user.id,
                purpose=purpose,
                token_hash=digest(token),
                expires_at=now + lifetime,
            )
        )
        return user.email, purpose, token


def set_password(db: Session, token: str, password: str, purpose: ActionPurpose) -> None:
    now = datetime.now(UTC)
    with db.begin():
        user = repo.consume_token(db, purpose, digest(token), now)
        if user is None:
            raise AccountError(400, "INVALID_ACTION_TOKEN", "链接无效、已过期或已使用。")
        user.password_hash = passwords.hash(password)
        if purpose == "email_verify":
            user.email_verified_at = now
            db.add(Profile(user_id=user.id))
        else:
            repo.revoke_sessions(db, user.id, now)


def _invalid_login() -> AccountError:
    return AccountError(401, "INVALID_CREDENTIALS", "登录账号或密码不正确。")


def _local_admin(db: Session, settings: Settings, password: str) -> LoginResult:
    if not settings.dev_admin_login or settings.dev_admin_password is None:
        raise _invalid_login()
    expected = settings.dev_admin_password.get_secret_value()
    if not hmac.compare_digest(expected.encode(), password.encode()):
        raise _invalid_login()
    now = datetime.now(UTC)
    with db.begin():
        user = repo.lock_user_by_email(db, DEV_ADMIN_EMAIL)
        if user is None:
            user = repo.create_local_admin(db, DUMMY_HASH, now)
            if user is not None:
                db.add(Profile(user_id=user.id))
            else:
                user = repo.lock_user_by_email(db, DEV_ADMIN_EMAIL)
        if (
            user is None
            or user.role != "admin"
            or user.status != "active"
            or user.deleted_at
            or user.email_verified_at is None
        ):
            raise _invalid_login()
        return _issue_session(db, settings, user, now)


def _issue_session(db: Session, settings: Settings, user: User, now: datetime) -> LoginResult:
    token = token_urlsafe(32)
    session = AuthSession(
        user_id=user.id,
        session_token_hash=digest(token),
        expires_at=now + timedelta(hours=settings.auth_session_hours),
        last_seen_at=now,
    )
    user.last_login_at = now
    db.add(session)
    db.flush()
    return LoginResult(Principal(user.id, user.email, user.role, session.id, user.username), token)


def login(db: Session, settings: Settings, identifier: str, password: str) -> LoginResult:
    if identifier.lower() == DEV_ADMIN_EMAIL:
        raise _invalid_login()
    require_rate_limit(db, "login", identifier.lower(), 12)
    if identifier.lower() == "admin" and settings.dev_admin_login:
        return _local_admin(db, settings, password)
    with db.begin():
        user = repo.lock_user_by_login(db, identifier)
        valid = passwords.verify(password, user.password_hash if user else DUMMY_HASH)
        if not valid or user is None or user.status != "active" or user.deleted_at is not None:
            raise _invalid_login()
        if user.username is None and user.email_verified_at is None:
            raise _invalid_login()
        return _issue_session(db, settings, user, datetime.now(UTC))
