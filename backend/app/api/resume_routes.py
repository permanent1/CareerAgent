from typing import Annotated
from urllib.parse import unquote
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Request, Response
from starlette.concurrency import run_in_threadpool

from app.api.account_dependencies import BoundAccount, Database, require_origin
from app.api.contracts import ErrorEnvelope, ResponseEnvelope, success
from app.api.research_contracts import ResearchRunAccepted
from app.api.resume_contracts import (
    MatchHistory,
    MatchResult,
    MutationResult,
    PersonalSkill,
    PersonalSkills,
    ResumeAIRequest,
    ResumeConfirm,
    ResumeDetail,
    ResumeList,
    ResumeText,
    SkillSubmission,
)
from app.domain.accounts import AccountError
from app.domain.resume import MAX_PDF_BYTES
from app.services import matching, research, resumes
from app.services.accounts import require_rate_limit

router = APIRouter(
    prefix="/api/v1",
    tags=["Resumes and matching"],
    responses={
        code: {"model": ErrorEnvelope} for code in (401, 403, 404, 409, 413, 415, 422, 429, 503)
    },
)
write = [Depends(require_origin)]


@router.post("/resumes/{resume_id}/parse", status_code=202, dependencies=write)
def parse_with_ai(
    request: Request, resume_id: UUID, body: ResumeAIRequest, db: Database, account: BoundAccount
) -> ResponseEnvelope[ResearchRunAccepted]:
    require_rate_limit(db, "resume_ai", str(account.principal.user_id), 10)
    return success(
        request,
        research.create(
            db,
            request.app.state.settings,
            account.principal.user_id,
            request.state.request_id,
            None,
            resume_id=resume_id,
        ),
    )


@router.get("/resumes")
def list_resumes(
    request: Request, db: Database, account: BoundAccount
) -> ResponseEnvelope[ResumeList]:
    return success(request, ResumeList(items=resumes.list_resumes(db, account.principal.user_id)))


@router.post("/resumes", status_code=201, dependencies=write)
def import_text(
    request: Request, body: ResumeText, db: Database, account: BoundAccount
) -> ResponseEnvelope[ResumeDetail]:
    return success(
        request,
        resumes.create_resume(
            db,
            request.app.state.settings,
            account.principal.user_id,
            body.text.encode(),
            "text/plain",
            "粘贴的简历.txt",
        ),
    )


@router.post(
    "/resumes/pdf",
    status_code=201,
    dependencies=write,
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {"application/pdf": {"schema": {"type": "string", "format": "binary"}}},
        }
    },
)
async def upload_pdf(
    request: Request,
    db: Database,
    account: BoundAccount,
    file_name: Annotated[str | None, Header(alias="X-File-Name", max_length=1440)] = None,
) -> ResponseEnvelope[ResumeDetail]:
    if request.headers.get("content-type", "").split(";", 1)[0].lower() != "application/pdf":
        raise AccountError(415, "PDF_TYPE_REQUIRED", "请选择 PDF 格式的简历。")
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > MAX_PDF_BYTES:
            raise AccountError(413, "PDF_TOO_LARGE", "PDF 大小不能超过 4 MiB。")
        data.extend(chunk)
    result = await run_in_threadpool(
        resumes.create_resume,
        db,
        request.app.state.settings,
        account.principal.user_id,
        bytes(data),
        "application/pdf",
        unquote(file_name) if file_name else "简历.pdf",
    )
    return success(request, result)


@router.get("/resumes/{resume_id}")
def get_resume(
    request: Request, resume_id: UUID, db: Database, account: BoundAccount
) -> ResponseEnvelope[ResumeDetail]:
    return success(request, resumes.resume_detail(db, account.principal.user_id, resume_id))


@router.post("/resumes/{resume_id}/confirm", dependencies=write)
def confirm_resume(
    request: Request, resume_id: UUID, body: ResumeConfirm, db: Database, account: BoundAccount
) -> ResponseEnvelope[ResumeDetail]:
    return success(request, resumes.confirm_resume(db, account.principal.user_id, resume_id, body))


@router.get(
    "/resumes/{resume_id}/file",
    response_class=Response,
    responses={
        200: {
            "content": {
                "application/octet-stream": {"schema": {"type": "string", "format": "binary"}}
            }
        }
    },
)
def download(request: Request, resume_id: UUID, db: Database, account: BoundAccount) -> Response:
    mime, data = resumes.download_resume(
        db, request.app.state.settings, account.principal.user_id, resume_id
    )
    name = "resume.pdf" if mime == "application/pdf" else "resume.txt"
    return Response(
        data,
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": f'attachment; filename="{name}"',
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.delete("/resumes/{resume_id}", dependencies=write)
def delete_resume(
    request: Request, resume_id: UUID, db: Database, account: BoundAccount
) -> ResponseEnvelope[MutationResult]:
    resumes.delete_resume(db, request.app.state.settings, account.principal.user_id, resume_id)
    return success(request, MutationResult())


@router.get("/profile/skills")
def list_skills(
    request: Request, db: Database, account: BoundAccount
) -> ResponseEnvelope[PersonalSkills]:
    return success(
        request, PersonalSkills(items=resumes.list_skills(db, account.principal.user_id))
    )


@router.post("/profile/skills", status_code=201, dependencies=write)
def add_skill(
    request: Request, body: SkillSubmission, db: Database, account: BoundAccount
) -> ResponseEnvelope[PersonalSkill]:
    return success(request, resumes.add_skill(db, account.principal.user_id, body))


@router.delete("/profile/skills/{skill_id}", dependencies=write)
def delete_skill(
    request: Request, skill_id: UUID, db: Database, account: BoundAccount
) -> ResponseEnvelope[MutationResult]:
    resumes.remove_skill(db, account.principal.user_id, skill_id)
    return success(request, MutationResult())


@router.post("/jobs/{job_id}/match", dependencies=write)
def analyze_job(
    request: Request, job_id: UUID, db: Database, account: BoundAccount
) -> ResponseEnvelope[MatchResult]:
    return success(request, matching.analyze(db, account.principal.user_id, job_id))


@router.get("/jobs/{job_id}/match")
def match_history(
    request: Request, job_id: UUID, db: Database, account: BoundAccount
) -> ResponseEnvelope[MatchHistory]:
    return success(
        request, MatchHistory(items=matching.history(db, account.principal.user_id, job_id))
    )
