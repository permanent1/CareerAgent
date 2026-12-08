from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import select

from app.api.account_dependencies import (
    Account,
    BoundAccount,
    Database,
    require_admin,
    require_origin,
)
from app.api.admin_contracts import Reason
from app.api.contracts import ErrorEnvelope, ResponseEnvelope, success
from app.api.learning_contracts import (
    Answer,
    Attempt,
    CurriculumChange,
    FeedbackInput,
    FeedbackTicket,
    Items,
    Plan,
    PlanCreate,
    PlanSummary,
    PlanUpdate,
    Progress,
    ProgressChange,
    Regenerate,
    SkillDetail,
    SkillGraph,
    SkillInfo,
    Target,
    TutorHistory,
    TutorThread,
    TutorTurn,
)
from app.db.jobs import Job, JobEvidence
from app.db.learning import SkillFeedback
from app.domain.accounts import Principal
from app.repositories.jobs import visible_jobs
from app.services import learning_catalog as catalog
from app.services import learning_records as records
from app.services import learning_tutor as tutor
from app.services.accounts import require_rate_limit
from app.services.admin import audit, count_event

router = APIRouter(
    prefix="/api/v1/learning",
    tags=["Learning"],
    responses={code: {"model": ErrorEnvelope} for code in (401, 403, 404, 409, 422, 429, 503)},
)
write = [Depends(require_origin)]


def admin(account: BoundAccount) -> Principal:
    return require_admin(account)


def public_ticket(db: Database, row: SkillFeedback) -> FeedbackTicket:
    item = FeedbackTicket.model_validate(row)
    if item.evidence_id and not db.scalar(
        select(JobEvidence.id).where(
            JobEvidence.id == item.evidence_id,
            JobEvidence.job_id.in_(visible_jobs(None, "public").with_only_columns(Job.id)),
        )
    ):
        item.evidence_id = None
    return item


@router.get("/catalog")
def list_skills(
    request: Request, db: Database, _account: Account
) -> ResponseEnvelope[Items[SkillInfo]]:
    with db.begin():
        return success(request, Items[SkillInfo](items=catalog.skills(db)))


@router.post("/graph", dependencies=write)
def get_graph(
    request: Request, db: Database, account: BoundAccount, body: Target
) -> ResponseEnvelope[SkillGraph]:
    with db.begin():
        return success(request, catalog.graph(db, account.principal.user_id, body))


@router.get("/skills/{skill_id}")
def get_skill(
    request: Request, db: Database, account: Account, skill_id: UUID
) -> ResponseEnvelope[SkillDetail]:
    with db.begin():
        return success(
            request,
            records.detail(db, request.app.state.settings, account.principal.user_id, skill_id),
        )


@router.patch("/skills/{skill_id}/progress", dependencies=write)
def save_progress(
    request: Request, db: Database, account: BoundAccount, skill_id: UUID, body: ProgressChange
) -> ResponseEnvelope[Progress]:
    with db.begin():
        return success(
            request, records.save_progress(db, account.principal.user_id, skill_id, body)
        )


@router.post("/questions/{question_id}/attempts", status_code=201, dependencies=write)
def answer(
    request: Request, db: Database, account: BoundAccount, question_id: UUID, body: Answer
) -> ResponseEnvelope[Attempt]:
    owner = account.principal.user_id
    require_rate_limit(db, "learning_attempt", str(owner), 40)
    with db.begin():
        return success(request, records.grade(db, owner, question_id, body))


@router.post("/skills/{skill_id}/feedback", status_code=201, dependencies=write)
def file_feedback(
    request: Request, db: Database, account: BoundAccount, skill_id: UUID, body: FeedbackInput
) -> ResponseEnvelope[FeedbackTicket]:
    owner = account.principal.user_id
    require_rate_limit(db, "learning_feedback", str(owner), 12)
    with db.begin():
        return success(request, catalog.feedback(db, owner, skill_id, body))


@router.patch("/admin/skills/{skill_id}", dependencies=write)
def edit_skill(
    request: Request,
    db: Database,
    skill_id: UUID,
    body: CurriculumChange,
    actor: Annotated[Principal, Depends(admin)],
) -> ResponseEnvelope[SkillInfo]:
    with db.begin():
        updated = catalog.update_skill(db, skill_id, body)
        audit(
            db,
            actor.user_id,
            request.state.request_id,
            "skill.update",
            "skill",
            skill_id,
            body.reason or "学习中心词典维护",
            {"version": body.expected_version},
            {"version": updated.version},
        )
        return success(request, updated)


@router.get("/admin/feedback", dependencies=[Depends(admin)])
def list_feedback(request: Request, db: Database) -> ResponseEnvelope[Items[FeedbackTicket]]:
    with db.begin():
        rows = db.scalars(
            select(SkillFeedback)
            .where(SkillFeedback.resolved_at.is_(None))
            .order_by(SkillFeedback.created_at.desc(), SkillFeedback.id)
            .limit(50)
        )
        return success(
            request,
            Items[FeedbackTicket](items=[public_ticket(db, row) for row in rows]),
        )


@router.post("/admin/feedback/{feedback_id}/resolve", dependencies=write)
def resolve_feedback(
    request: Request,
    db: Database,
    feedback_id: UUID,
    actor: Annotated[Principal, Depends(admin)],
    body: Reason | None = None,
) -> ResponseEnvelope[FeedbackTicket]:
    with db.begin():
        catalog.review_feedback(db, feedback_id)
        audit(
            db,
            actor.user_id,
            request.state.request_id,
            "skill.feedback_resolved",
            "skill_feedback",
            feedback_id,
            body.reason if body else "学习中心反馈已审核",
            {},
            {"resolved": True},
        )
        return success(request, public_ticket(db, db.get(SkillFeedback, feedback_id)))


@router.get("/plans")
def list_plans(
    request: Request, db: Database, account: Account
) -> ResponseEnvelope[Items[PlanSummary]]:
    with db.begin():
        return success(
            request, Items[PlanSummary](items=records.list_plans(db, account.principal.user_id))
        )


@router.post("/plans", status_code=201, dependencies=write)
def create_plan(
    request: Request, db: Database, account: BoundAccount, body: PlanCreate
) -> ResponseEnvelope[Plan]:
    owner = account.principal.user_id
    require_rate_limit(db, "learning_plan", str(owner), 20)
    with db.begin():
        plan = records.create_plan(db, owner, body)
        count_event(db, "learning_plan_generated")
        return success(request, plan)


@router.get("/plans/{plan_id}")
def get_plan(
    request: Request, db: Database, account: Account, plan_id: UUID
) -> ResponseEnvelope[Plan]:
    with db.begin():
        return success(request, records.get_plan(db, account.principal.user_id, plan_id))


@router.patch("/plans/{plan_id}", dependencies=write)
def update_plan(
    request: Request, db: Database, account: BoundAccount, plan_id: UUID, body: PlanUpdate
) -> ResponseEnvelope[Plan]:
    with db.begin():
        return success(request, records.update_plan(db, account.principal.user_id, plan_id, body))


@router.post("/plans/{plan_id}/regenerate", status_code=201, dependencies=write)
def regenerate(
    request: Request, db: Database, account: BoundAccount, plan_id: UUID, body: Regenerate
) -> ResponseEnvelope[Plan]:
    owner = account.principal.user_id
    require_rate_limit(db, "learning_plan", str(owner), 20)
    with db.begin():
        plan = records.regenerate(db, owner, plan_id, body)
        count_event(db, "learning_plan_generated")
        return success(request, plan)


@router.get("/skills/{skill_id}/sessions")
def sessions(
    request: Request, db: Database, account: Account, skill_id: UUID
) -> ResponseEnvelope[Items[TutorThread]]:
    with db.begin():
        return success(
            request,
            Items[TutorThread](items=tutor.threads(db, account.principal.user_id, skill_id)),
        )


@router.post("/skills/{skill_id}/sessions", status_code=201, dependencies=write)
def start_tutor(
    request: Request, db: Database, account: BoundAccount, skill_id: UUID
) -> ResponseEnvelope[TutorThread]:
    owner = account.principal.user_id
    require_rate_limit(db, "tutor_session", str(owner), 24)
    with db.begin():
        return success(request, tutor.start(db, owner, skill_id))


@router.get("/tutor/{session_id}")
def get_tutor(
    request: Request,
    db: Database,
    account: Account,
    session_id: UUID,
    before: Annotated[int | None, Query(ge=1)] = None,
) -> ResponseEnvelope[TutorHistory]:
    with db.begin():
        return success(request, tutor.history(db, account.principal.user_id, session_id, before))


@router.post("/tutor/{session_id}/messages", dependencies=write)
def send_tutor(
    request: Request, db: Database, account: BoundAccount, session_id: UUID, body: TutorTurn
) -> ResponseEnvelope[TutorHistory]:
    owner = account.principal.user_id
    require_rate_limit(db, "tutor_message", str(owner), 50)
    return success(request, tutor.turn(db, request.app.state.settings, owner, session_id, body))
