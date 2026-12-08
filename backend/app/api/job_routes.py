import re
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Request

from app.api.account_dependencies import (
    BoundAccount,
    Database,
    active_principal,
    require_origin,
    valid_csrf,
)
from app.api.contracts import ErrorEnvelope, ResponseEnvelope, success
from app.api.job_contracts import (
    DeleteSearch,
    ImportJob,
    JobDetail,
    JobHistory,
    JobPage,
    JobQuery,
    SavedSearchItem,
    SavedSearchPage,
    SaveJobSearch,
    SnapshotDetail,
)
from app.services import jobs
from app.services.accounts import csrf_token

job_router = APIRouter(
    prefix="/api/v1",
    tags=["Jobs"],
    responses={code: {"model": ErrorEnvelope} for code in (401, 403, 404, 422, 429, 503)},
)
write = [Depends(require_origin)]


def _optional_owner(
    request: Request,
    db: Database,
    supplied: Annotated[str | None, Header(alias="X-CSRF-Token")] = None,
) -> UUID | None:
    cookie = request.cookies.get(request.app.state.settings.session_cookie_name, "")
    if (
        supplied is None
        or not re.fullmatch(r"[A-Za-z0-9_-]{43}", cookie)
        or not valid_csrf(supplied, csrf_token(cookie))
    ):
        return None
    principal = active_principal(request, db, cookie)
    return principal.user_id if principal else None


OptionalOwner = Annotated[UUID | None, Depends(_optional_owner)]


@job_router.get("/jobs")
def search_jobs(
    request: Request, filters: Annotated[JobQuery, Query()], db: Database, owner: OptionalOwner
) -> ResponseEnvelope[JobPage]:
    return success(request, jobs.find_jobs(db, request.app.state.settings, owner, filters))


@job_router.get("/jobs/{job_id}")
def get_job(
    request: Request, job_id: UUID, db: Database, owner: OptionalOwner
) -> ResponseEnvelope[JobDetail]:
    return success(request, jobs.job_detail(db, job_id, owner))


@job_router.get("/jobs/{job_id}/history")
def get_job_history(
    request: Request, job_id: UUID, db: Database, owner: OptionalOwner
) -> ResponseEnvelope[JobHistory]:
    return success(request, jobs.job_history(db, job_id, owner))


@job_router.get("/jobs/{job_id}/snapshots/{snapshot_id}")
def get_job_snapshot(
    request: Request, job_id: UUID, snapshot_id: UUID, db: Database, owner: OptionalOwner
) -> ResponseEnvelope[SnapshotDetail]:
    return success(request, jobs.snapshot_detail(db, job_id, snapshot_id, owner))


@job_router.post("/job-imports", status_code=201, dependencies=write)
def create_import(
    request: Request, body: ImportJob, db: Database, account: BoundAccount
) -> ResponseEnvelope[JobDetail]:
    return success(
        request, jobs.import_job(db, request.app.state.settings, account.principal.user_id, body)
    )


@job_router.get("/saved-searches")
def get_saved_searches(
    request: Request, db: Database, account: BoundAccount
) -> ResponseEnvelope[SavedSearchPage]:
    return success(
        request, SavedSearchPage(items=jobs.list_saved_searches(db, account.principal.user_id))
    )


@job_router.post("/saved-searches", status_code=201, dependencies=write)
def create_saved_search(
    request: Request, body: SaveJobSearch, db: Database, account: BoundAccount
) -> ResponseEnvelope[SavedSearchItem]:
    return success(request, jobs.save_search(db, account.principal.user_id, body))


@job_router.delete("/saved-searches/{search_id}", dependencies=write)
def delete_saved_search(
    request: Request, search_id: UUID, db: Database, account: BoundAccount
) -> ResponseEnvelope[DeleteSearch]:
    jobs.remove_saved_search(db, account.principal.user_id, search_id)
    return success(request, DeleteSearch())
