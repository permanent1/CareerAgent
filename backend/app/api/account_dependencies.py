import hmac
import re
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated

from fastapi import Depends, Header, Request
from sqlalchemy.orm import Session

from app.domain.accounts import DEV_ADMIN_EMAIL, AccountError, Principal
from app.repositories.accounts import get_principal
from app.services.accounts import csrf_token, digest


def get_db(request: Request) -> Iterator[Session]:
    factory = request.app.state.session_factory
    if factory is None:
        raise AccountError(503, "DATABASE_UNAVAILABLE", "账户服务暂不可用。")
    with factory() as db:
        yield db


def require_origin(request: Request) -> None:
    origin = request.headers.get("origin")
    expected = request.app.state.settings.public_base_url
    if origin is not None and origin != expected:
        raise AccountError(403, "INVALID_ORIGIN", "请求来源无效。")


def require_cookie(request: Request) -> str:
    token = request.cookies.get(request.app.state.settings.session_cookie_name, "")
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
        raise AccountError(401, "UNAUTHENTICATED", "请先登录。")
    return token


Database = Annotated[Session, Depends(get_db)]


@dataclass(frozen=True, slots=True)
class Authenticated:
    principal: Principal
    csrf: str


def active_principal(request: Request, db: Database, token: str) -> Principal | None:
    with db.begin():
        principal = get_principal(db, digest(token), datetime.now(UTC))
    if (
        principal
        and (principal.email or "").lower() == DEV_ADMIN_EMAIL
        and not request.app.state.settings.dev_admin_login
    ):
        return None
    return principal


def require_account(
    request: Request, token: Annotated[str, Depends(require_cookie)], db: Database
) -> Authenticated:
    principal = active_principal(request, db, token)
    if principal is None:
        raise AccountError(401, "UNAUTHENTICATED", "会话已失效，请重新登录。")
    return Authenticated(principal, csrf_token(token))


Account = Annotated[Authenticated, Depends(require_account)]


def require_session_csrf(
    account: Account,
    csrf_header: Annotated[str | None, Header(alias="X-CSRF-Token")] = None,
) -> Authenticated:
    if not valid_csrf(csrf_header, account.csrf):
        raise AccountError(403, "INVALID_CSRF_TOKEN", "会话校验失败，请刷新页面后重试。")
    return account


def valid_csrf(supplied: str | None, expected: str) -> bool:
    return (
        supplied is not None
        and len(supplied) == len(expected)
        and supplied.isascii()
        and hmac.compare_digest(supplied, expected)
    )


BoundAccount = Annotated[Authenticated, Depends(require_session_csrf)]


def require_admin(account: Account) -> Principal:
    if account.principal.role != "admin":
        raise AccountError(403, "FORBIDDEN", "需要管理员权限。")
    return account.principal
