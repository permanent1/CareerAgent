from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request

from app.api.account_dependencies import Account, BoundAccount, Database, require_origin
from app.api.contracts import ErrorEnvelope, ResponseEnvelope, success
from app.api.job_action_contracts import (
    ApplicationItem,
    CreateApplication,
    CreateSubscription,
    Inbox,
    JobActionState,
    ListItems,
    MarkRead,
    Removed,
    SavedJobItem,
    SubscriptionItem,
    UpdateApplication,
    UpdateSubscription,
)
from app.services import job_actions as actions
from app.services import job_notifications as notices
from app.services.accounts import require_rate_limit

router = APIRouter(
    prefix="/api/v1",
    tags=["Job actions"],
    responses={code: {"model": ErrorEnvelope} for code in (401, 403, 404, 409, 422, 429, 503)},
)
write = [Depends(require_origin)]
type Limit = Annotated[int, Query(ge=1, le=100)]


@router.get("/jobs/{job_id}/actions")
def state(
    request: Request, db: Database, account: Account, job_id: UUID
) -> ResponseEnvelope[JobActionState]:
    with db.begin():
        return success(request, actions.action_state(db, account.principal.user_id, job_id))


@router.get("/saved-jobs")
def saved_jobs(
    request: Request, db: Database, account: Account, limit: Limit = 50
) -> ResponseEnvelope[ListItems[SavedJobItem]]:
    with db.begin():
        return success(
            request, ListItems(items=actions.saved_list(db, account.principal.user_id, limit))
        )


@router.put("/saved-jobs/{job_id}", dependencies=write)
def save_job(
    request: Request, db: Database, account: BoundAccount, job_id: UUID
) -> ResponseEnvelope[JobActionState]:
    with db.begin():
        return success(request, actions.save(db, account.principal.user_id, job_id, True))


@router.delete("/saved-jobs/{job_id}", dependencies=write)
def remove_job(
    request: Request, db: Database, account: BoundAccount, job_id: UUID
) -> ResponseEnvelope[JobActionState]:
    with db.begin():
        return success(request, actions.save(db, account.principal.user_id, job_id, False))


@router.get("/applications")
def applications(
    request: Request,
    db: Database,
    account: Account,
    archived: bool = False,
    limit: Limit = 100,
    offset: Annotated[int, Query(ge=0, le=10000)] = 0,
) -> ResponseEnvelope[ListItems[ApplicationItem]]:
    with db.begin():
        return success(
            request,
            ListItems(
                items=actions.list_applications(
                    db, account.principal.user_id, archived, limit, offset
                )
            ),
        )


@router.post("/applications", status_code=201, dependencies=write)
def create_application(
    request: Request, db: Database, account: BoundAccount, body: CreateApplication
) -> ResponseEnvelope[ApplicationItem]:
    owner = account.principal.user_id
    require_rate_limit(db, "application_create", str(owner), 40)
    with db.begin():
        return success(request, actions.create(db, owner, body))


@router.get("/applications/{app_id}")
def get_application(
    request: Request, db: Database, account: Account, app_id: UUID
) -> ResponseEnvelope[ApplicationItem]:
    with db.begin():
        return success(request, actions.detail(db, account.principal.user_id, app_id))


@router.patch("/applications/{app_id}", dependencies=write)
def change_application(
    request: Request, db: Database, account: BoundAccount, app_id: UUID, body: UpdateApplication
) -> ResponseEnvelope[ApplicationItem]:
    with db.begin():
        return success(request, actions.update(db, account.principal.user_id, app_id, body))


@router.get("/subscriptions")
def subscriptions(
    request: Request, db: Database, account: Account
) -> ResponseEnvelope[ListItems[SubscriptionItem]]:
    with db.begin():
        return success(
            request, ListItems(items=notices.subscriptions(db, account.principal.user_id))
        )


@router.post("/subscriptions", status_code=201, dependencies=write)
def create_subscription(
    request: Request, db: Database, account: BoundAccount, body: CreateSubscription
) -> ResponseEnvelope[SubscriptionItem]:
    owner = account.principal.user_id
    require_rate_limit(db, "job_subscription", str(owner), 30)
    with db.begin():
        return success(request, notices.add(db, owner, body))


@router.patch("/subscriptions/{subscription_id}", dependencies=write)
def change_subscription(
    request: Request,
    db: Database,
    account: BoundAccount,
    subscription_id: UUID,
    body: UpdateSubscription,
) -> ResponseEnvelope[SubscriptionItem]:
    with db.begin():
        return success(request, notices.edit(db, account.principal.user_id, subscription_id, body))


@router.delete("/subscriptions/{subscription_id}", dependencies=write)
def delete_subscription(
    request: Request, db: Database, account: BoundAccount, subscription_id: UUID
) -> ResponseEnvelope[Removed]:
    with db.begin():
        notices.remove(db, account.principal.user_id, subscription_id)
        return success(request, Removed())


@router.get("/notifications")
def notifications(
    request: Request,
    db: Database,
    account: Account,
    limit: Limit = 40,
    unread_only: bool = False,
    offset: Annotated[int, Query(ge=0, le=10000)] = 0,
) -> ResponseEnvelope[Inbox]:
    with db.begin():
        return success(
            request, notices.inbox(db, account.principal.user_id, limit, unread_only, offset)
        )


@router.patch("/notifications/{notification_id}", dependencies=write)
def change_notice(
    request: Request, db: Database, account: BoundAccount, notification_id: UUID, body: MarkRead
) -> ResponseEnvelope[Inbox]:
    owner = account.principal.user_id
    with db.begin():
        notices.mark_read(db, owner, notification_id, body.read)
        return success(request, notices.inbox(db, owner, 40, False))
