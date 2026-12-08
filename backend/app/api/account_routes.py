from datetime import UTC, datetime
from urllib.parse import urlencode

from fastapi import APIRouter, BackgroundTasks, Depends, Request, Response

from app.api.account_contracts import (
    AccountStatus,
    AuthOptions,
    EmailActionSubmission,
    LoginSubmission,
    Me,
    PasswordSubmission,
    ProfileDocument,
    RegistrationAccess,
    RegistrationAccessSubmission,
    UsernameRegistration,
)
from app.api.account_dependencies import Account, BoundAccount, Database, require_origin
from app.api.contracts import ErrorEnvelope, ResponseEnvelope, success
from app.domain.accounts import ActionPurpose, Principal
from app.integrations import mail
from app.repositories.accounts import revoke_sessions
from app.services import accounts, profiles

account_router = APIRouter(
    prefix="/api/v1",
    tags=["Account"],
    responses={code: {"model": ErrorEnvelope} for code in (400, 401, 403, 404, 409, 422, 429, 503)},
)
write = [Depends(require_origin)]


@account_router.get("/auth/options")
def get_auth_options(request: Request) -> ResponseEnvelope[AuthOptions]:
    return success(request, AuthOptions(dev_admin_login=request.app.state.settings.dev_admin_login))


def _request_email(
    request: Request,
    db: Database,
    background: BackgroundTasks,
    body: EmailActionSubmission,
    purpose: ActionPurpose,
) -> ResponseEnvelope[AccountStatus]:
    settings = request.app.state.settings
    delivery = accounts.request_action(db, settings, body.email, purpose)
    if delivery is not None:
        recipient, _, token = delivery
        path = "/verify-email" if purpose == "email_verify" else "/reset-password"
        query = "?" + urlencode({"next": body.next_path}) if body.next_path else ""
        url = (
            settings.public_base_url
            + settings.web_base_path.rstrip("/")
            + path
            + query
            + "#"
            + urlencode({"token": token})
        )
        background.add_task(mail.send_mail, settings, recipient, purpose, url)
    return success(request, AccountStatus(status="accepted"))


@account_router.post("/auth/registration-access", dependencies=write)
def registration_access(
    request: Request, body: RegistrationAccessSubmission, db: Database
) -> ResponseEnvelope[RegistrationAccess]:
    client = request.client.host if request.client else "unknown"
    token = accounts.registration_access(db, request.app.state.settings, body.passphrase, client)
    return success(request, RegistrationAccess(registration_token=token))


@account_router.post("/auth/register", status_code=201, dependencies=write)
def register(
    request: Request, body: UsernameRegistration, db: Database
) -> ResponseEnvelope[AccountStatus]:
    accounts.register_username(db, body.username, body.password, body.registration_token)
    return success(request, AccountStatus(status="registered"))


@account_router.post("/auth/email/verify", dependencies=write)
def verify_email(
    request: Request, body: PasswordSubmission, db: Database
) -> ResponseEnvelope[AccountStatus]:
    accounts.set_password(db, body.token, body.password, "email_verify")
    return success(request, AccountStatus(status="verified"))


@account_router.post("/auth/password-reset/request", status_code=202, dependencies=write)
def request_reset(
    request: Request, body: EmailActionSubmission, db: Database, background: BackgroundTasks
) -> ResponseEnvelope[AccountStatus]:
    return _request_email(request, db, background, body, "password_reset")


@account_router.post("/auth/password-reset/confirm", dependencies=write)
def confirm_reset(
    request: Request, response: Response, body: PasswordSubmission, db: Database
) -> ResponseEnvelope[AccountStatus]:
    accounts.set_password(db, body.token, body.password, "password_reset")
    _clear_cookie(request, response)
    return success(request, AccountStatus(status="password_reset"))


def _me(principal: Principal, csrf: str) -> Me:
    return Me(
        id=principal.user_id,
        email=principal.email,
        username=principal.username,
        role=principal.role,
        csrf_token=csrf,
    )


@account_router.post("/auth/login", dependencies=write)
def login(
    request: Request, response: Response, body: LoginSubmission, db: Database
) -> ResponseEnvelope[Me]:
    settings = request.app.state.settings
    result = accounts.login(db, settings, body.username or str(body.email), body.password)
    response.set_cookie(
        key=settings.session_cookie_name,
        value=result.session_token,
        max_age=settings.auth_session_hours * 3600,
        path="/",
        secure=settings.secure_session_cookie,
        httponly=True,
        samesite="lax",
    )
    return success(request, _me(result.principal, accounts.csrf_token(result.session_token)))


def _clear_cookie(request: Request, response: Response) -> None:
    settings = request.app.state.settings
    response.delete_cookie(
        settings.session_cookie_name,
        path="/",
        httponly=True,
        secure=settings.secure_session_cookie,
        samesite="lax",
    )


@account_router.post("/auth/logout", dependencies=write)
def logout(
    request: Request, response: Response, account: BoundAccount, db: Database
) -> ResponseEnvelope[AccountStatus]:
    principal = account.principal
    with db.begin():
        revoke_sessions(db, principal.user_id, datetime.now(UTC), principal.session_id)
    _clear_cookie(request, response)
    return success(request, AccountStatus(status="signed_out"))


@account_router.get("/me")
def get_me(request: Request, account: Account) -> ResponseEnvelope[Me]:
    return success(request, _me(account.principal, account.csrf))


@account_router.get("/profile")
def get_profile(
    request: Request, account: BoundAccount, db: Database
) -> ResponseEnvelope[ProfileDocument]:
    result = profiles.profile_for_user(db, account.principal.user_id)
    return success(request, ProfileDocument.model_validate(result))


@account_router.patch("/profile", dependencies=write)
def patch_profile(
    request: Request, body: ProfileDocument, account: BoundAccount, db: Database
) -> ResponseEnvelope[ProfileDocument]:
    fields = body.model_dump(mode="json", exclude_unset=True, exclude={"profile_version"})
    result = profiles.update_profile(db, account.principal.user_id, body.profile_version, fields)
    return success(request, ProfileDocument.model_validate(result))
