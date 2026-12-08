from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Request, Response
from sqlalchemy import select

from app.api.account_dependencies import (
    Account,
    BoundAccount,
    Database,
    require_admin,
    require_origin,
)
from app.api.account_routes import _clear_cookie
from app.api.admin_contracts import (
    AccountExport,
    AuditItem,
    DeleteAccount,
    DeletionReceipt,
    DeletionStatus,
    EditManagedUser,
    FeedbackItem,
    FeedbackReview,
    JobCorrection,
    JobReview,
    JobVerification,
    JobVerificationResult,
    ManagedUser,
    ManagedUserPage,
    OfficialClick,
    OpsDashboard,
    ResourceItem,
    ResourceReview,
    SourceChange,
    SourceItem,
    UserFeedbackInput,
)
from app.api.contracts import ErrorEnvelope, ResponseEnvelope, success
from app.api.job_action_contracts import ListItems
from app.db.admin import AdminAudit
from app.db.learning import LearningResource
from app.domain.accounts import AccountError, Principal
from app.domain.jobs import safe_display_url
from app.repositories import jobs
from app.services import account_data, admin, job_verification, user_management
from app.services.accounts import require_rate_limit

router = APIRouter(
    prefix="/api/v1",
    tags=["Operations"],
    responses={code: {"model": ErrorEnvelope} for code in (401, 403, 404, 409, 422, 429, 503)},
)
type Offset = Annotated[int, Query(ge=0, le=10000)]
Admin = Annotated[Principal, Depends(require_admin)]


def admin_write(account: BoundAccount) -> Principal:
    return require_admin(account)


BoundAdmin = Annotated[Principal, Depends(admin_write)]
write = [Depends(require_origin)]


@router.get("/admin/users")
def managed_users(
    request: Request,
    db: Database,
    _actor: Admin,
    q: Annotated[str, Query(max_length=100)] = "",
    page: Annotated[int, Query(ge=1, le=10000)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> ResponseEnvelope[ManagedUserPage]:
    return success(request, user_management.list_users(db, q.strip(), page, page_size))


@router.patch("/admin/users/{identifier}", dependencies=write)
def edit_managed_user(
    identifier: UUID,
    request: Request,
    db: Database,
    actor: BoundAdmin,
    body: EditManagedUser,
) -> ResponseEnvelope[ManagedUser]:
    require_rate_limit(db, "admin_user_edit", str(actor.user_id), 30)
    return success(
        request,
        user_management.edit_user(db, actor.user_id, identifier, request.state.request_id, body),
    )


@router.post("/admin/job-verifications", dependencies=write)
def verify_job_batch(
    request: Request, body: JobVerification, db: Database, actor: BoundAdmin
) -> ResponseEnvelope[JobVerificationResult]:
    return success(
        request, job_verification.verify_jobs(db, actor.user_id, request.state.request_id, body)
    )


@router.get("/feedback")
def my_feedback(
    request: Request, db: Database, account: Account, offset: Offset = 0
) -> ResponseEnvelope[ListItems[FeedbackItem]]:
    with db.begin():
        rows = admin.feedback(db, account.principal.user_id, offset)
        return success(request, ListItems(items=[FeedbackItem.model_validate(row) for row in rows]))


@router.post("/feedback", status_code=201, dependencies=write)
def submit_feedback(
    request: Request, db: Database, account: BoundAccount, body: UserFeedbackInput
) -> ResponseEnvelope[FeedbackItem]:
    owner = account.principal.user_id
    require_rate_limit(db, "feedback", str(owner), 12)
    with db.begin():
        return success(request, FeedbackItem.model_validate(admin.file_feedback(db, owner, body)))


@router.get("/admin/feedback")
def feedback_queue(
    request: Request, db: Database, _actor: Admin, offset: Offset = 0
) -> ResponseEnvelope[ListItems[FeedbackItem]]:
    with db.begin():
        rows = admin.feedback(db, None, offset)
        return success(request, ListItems(items=[FeedbackItem.model_validate(row) for row in rows]))


@router.patch("/admin/feedback/{identifier}", dependencies=write)
def review_feedback(
    request: Request, db: Database, actor: BoundAdmin, identifier: UUID, body: FeedbackReview
) -> ResponseEnvelope[FeedbackItem]:
    with db.begin():
        row = admin.review_feedback(db, actor.user_id, request.state.request_id, identifier, body)
        return success(request, FeedbackItem.model_validate(row))


@router.get("/admin/sources")
def sources(
    request: Request, db: Database, _actor: Admin
) -> ResponseEnvelope[ListItems[SourceItem]]:
    with db.begin():
        return success(request, ListItems(items=admin.sources(db)))


@router.patch("/admin/sources/{identifier}", dependencies=write)
def source_change(
    request: Request, db: Database, actor: BoundAdmin, identifier: UUID, body: SourceChange
) -> ResponseEnvelope[SourceItem]:
    with db.begin():
        return success(
            request,
            admin.set_source(
                db, actor.user_id, request.state.request_id, identifier, body.enabled, body.reason
            ),
        )


@router.get("/admin/jobs")
def public_jobs(
    request: Request,
    db: Database,
    _actor: Admin,
    q: Annotated[str, Query(max_length=200)] = "",
    offset: Offset = 0,
) -> ResponseEnvelope[ListItems[JobReview]]:
    with db.begin():
        return success(request, ListItems(items=admin.public_jobs(db, q, offset)))


@router.get("/admin/jobs/{identifier}")
def job_review(
    request: Request, db: Database, _actor: Admin, identifier: UUID
) -> ResponseEnvelope[JobReview]:
    with db.begin():
        return success(request, admin.job_review(db, identifier))


@router.patch("/admin/jobs/{identifier}", dependencies=write)
def correct_job(
    request: Request, db: Database, actor: BoundAdmin, identifier: UUID, body: JobCorrection
) -> ResponseEnvelope[JobReview]:
    with db.begin():
        return success(
            request,
            admin.correct_job(db, actor.user_id, request.state.request_id, identifier, body),
        )


@router.get("/admin/resources")
def resources(
    request: Request, db: Database, _actor: Admin, offset: Offset = 0
) -> ResponseEnvelope[ListItems[ResourceItem]]:
    with db.begin():
        rows = db.scalars(
            select(LearningResource)
            .order_by(LearningResource.title, LearningResource.id)
            .offset(offset)
            .limit(40)
        )
        return success(request, ListItems(items=[ResourceItem.model_validate(row) for row in rows]))


@router.patch("/admin/resources/{identifier}", dependencies=write)
def resource_change(
    request: Request, db: Database, actor: BoundAdmin, identifier: UUID, body: ResourceReview
) -> ResponseEnvelope[ResourceItem]:
    with db.begin():
        row = admin.update_resource(db, actor.user_id, request.state.request_id, identifier, body)
        return success(request, ResourceItem.model_validate(row))


@router.get("/admin/audit")
def audit_log(
    request: Request, db: Database, _actor: Admin, offset: Offset = 0
) -> ResponseEnvelope[ListItems[AuditItem]]:
    with db.begin():
        rows = db.scalars(
            select(AdminAudit)
            .order_by(AdminAudit.created_at.desc(), AdminAudit.id)
            .offset(offset)
            .limit(40)
        )
        return success(request, ListItems(items=[AuditItem.model_validate(row) for row in rows]))


@router.get("/admin/dashboard")
def dashboard(request: Request, db: Database, _actor: Admin) -> ResponseEnvelope[OpsDashboard]:
    with db.begin():
        return success(request, admin.dashboard(db))


@router.post("/events/official-application-click", status_code=204, dependencies=write)
def official_click(request: Request, db: Database, body: OfficialClick) -> Response:
    require_rate_limit(
        db, "official_link_click", request.client.host if request.client else "web", 90
    )
    with db.begin():
        job = jobs.visible_job(db, body.job_id, None)
        if (
            not job
            or not job.is_listed
            or not job.last_verified_at
            or jobs.verification_label(job, datetime.now(UTC)) != "open_confirmed"
            or not safe_display_url(job.recruitment_url)
        ):
            raise AccountError(404, "OFFICIAL_LINK_UNAVAILABLE", "找不到该岗位的官方投递链接。")
        admin.count_event(db, "official_application_clicked")
    return Response(status_code=204)


@router.get("/account/export")
def export(
    request: Request, response: Response, db: Database, account: Account
) -> ResponseEnvelope[AccountExport]:
    require_rate_limit(db, "account_export", str(account.principal.user_id), 5)
    response.headers["Content-Disposition"] = 'attachment; filename="careeragent-account.json"'
    with db.begin():
        return success(request, account_data.export(db, account.principal.user_id))


@router.post("/account/delete-request", status_code=202, dependencies=write)
def delete_account(
    request: Request, response: Response, db: Database, account: BoundAccount, body: DeleteAccount
) -> ResponseEnvelope[DeletionReceipt]:
    owner = account.principal.user_id
    require_rate_limit(db, "account_delete_request", str(owner), 5)
    with db.begin():
        receipt = account_data.request_delete(db, request.app.state.settings, owner, body.password)
    _clear_cookie(request, response)
    return success(request, receipt)


@router.get("/account/delete-request/{identifier}")
def deletion_status(
    request: Request,
    db: Database,
    identifier: UUID,
    token: Annotated[str, Header(alias="X-Deletion-Token", pattern=r"^[A-Za-z0-9_-]{43}$")],
) -> ResponseEnvelope[DeletionStatus]:
    with db.begin():
        return success(request, account_data.deletion_status(db, identifier, token))
