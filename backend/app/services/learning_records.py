from datetime import UTC, datetime
from math import ceil
from uuid import UUID, uuid4

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.api.learning_contracts import (
    Answer,
    Attempt,
    Guide,
    Plan,
    PlanCreate,
    PlanItem,
    PlanSummary,
    PlanUpdate,
    Progress,
    ProgressChange,
    Question,
    Regenerate,
    SkillDetail,
    SkillInfo,
)
from app.api.research_contracts import SnapshotRef
from app.core.config import Settings
from app.db.learning import (
    LearningPlan,
    LearningPlanItem,
    LearningPlanJob,
    LearningProgress,
    PracticeAttempt,
    PracticeQuestion,
    Skill,
    SkillPrerequisite,
)
from app.db.resumes import ProfileSkill
from app.domain.accounts import AccountError
from app.domain.learning import skill_signal
from app.domain.resume import canonical_skill
from app.repositories import accounts, resumes
from app.services import learning_catalog, research_materials
from app.services.admin import count_event


def _signal(progress: LearningProgress):
    return skill_signal(progress.allow_matching, progress.passed_practice, progress.self_assessment)


def progress_for(db: Session, owner: UUID, skill_id: UUID) -> Progress:
    row = db.get(LearningProgress, (owner, skill_id))
    return Progress.model_validate(row) if row is not None else Progress(skill_id=skill_id)


def _lock_progress(db: Session, owner: UUID, skill_id: UUID) -> LearningProgress:
    db.execute(
        insert(LearningProgress)
        .values(user_id=owner, skill_id=skill_id, version=0)
        .on_conflict_do_nothing()
    )
    return db.get(LearningProgress, (owner, skill_id), with_for_update=True)


def save_progress(db: Session, owner: UUID, skill_id: UUID, body: ProgressChange) -> Progress:
    learning_catalog.require_skill(db, skill_id)
    profile = accounts.get_profile(db, owner, lock=True)
    row = _lock_progress(db, owner, skill_id)
    if row.version != body.expected_version:
        raise AccountError(409, "PROGRESS_VERSION_CONFLICT", "学习记录已更新，请刷新后再编辑。")
    old = _signal(row)
    if row.learning_status != "completed" and body.learning_status == "completed":
        count_event(db, "learning_task_completed")
    for field, value in body.model_dump(exclude={"expected_version"}).items():
        setattr(row, field, value)
    row.version += 1
    row.last_studied_at = datetime.now(UTC)
    if profile and _signal(row) != old:
        profile.profile_version += 1
    return Progress.model_validate(row)


def _attempts(db: Session, owner: UUID, skill_id: UUID) -> list[Attempt]:
    rows = db.scalars(
        select(PracticeAttempt)
        .join(PracticeQuestion)
        .where(
            PracticeAttempt.user_id == owner,
            PracticeQuestion.skill_id == skill_id,
        )
        .order_by(PracticeAttempt.submitted_at.desc(), PracticeAttempt.id.desc())
        .limit(20)
    )
    return [Attempt.model_validate(row) for row in rows]


def detail(db: Session, settings: Settings, owner: UUID, skill_id: UUID) -> SkillDetail:
    entry = learning_catalog.require_skill(db, skill_id)
    dependencies = db.scalars(
        select(Skill)
        .join(SkillPrerequisite, Skill.id == SkillPrerequisite.prerequisite_skill_id)
        .where(SkillPrerequisite.skill_id == skill_id)
        .order_by(Skill.code)
    )
    questions = db.scalars(
        select(PracticeQuestion)
        .where(PracticeQuestion.skill_id == skill_id, PracticeQuestion.review_status == "approved")
        .order_by(PracticeQuestion.question_type, PracticeQuestion.id)
    )
    return SkillDetail(
        **SkillInfo.model_validate(entry).model_dump(),
        guide=Guide.model_validate(entry.guide),
        prerequisites=[SkillInfo.model_validate(item) for item in dependencies],
        resources=learning_catalog.resources(db, skill_id),
        progress=progress_for(db, owner, skill_id),
        related_jobs=learning_catalog.related_jobs(db, owner, entry),
        questions=[Question.model_validate(row) for row in questions],
        recent_attempts=_attempts(db, owner, skill_id),
        external_tutor=bool(settings.learning_tutor_external_enabled and settings.llm_api_base_url),
    )


def grade(db: Session, owner: UUID, question_id: UUID, answer: Answer) -> Attempt:
    question = db.get(PracticeQuestion, question_id)
    if not question or question.review_status != "approved":
        raise AccountError(404, "QUESTION_NOT_FOUND", "找不到可用的练习题。")
    if question.version != answer.question_version:
        raise AccountError(409, "QUESTION_VERSION_CONFLICT", "题目已更新，请刷新后作答。")
    if question.question_type == "single_choice":
        if (
            answer.option is None
            or answer.option >= len(question.options)
            or answer.text is not None
        ):
            raise AccountError(422, "INVALID_PRACTICE_ANSWER", "请选择有效选项。")
        passed = answer.option == question.answer_key
        feedback = f"{'回答正确' if passed else '答案需复习'}。{question.explanation}"
    else:
        if not answer.text or answer.option is not None:
            raise AccountError(422, "INVALID_PRACTICE_ANSWER", "请填写简答内容。")
        passed, feedback = None, question.explanation
    row = PracticeAttempt(
        user_id=owner,
        question_id=question.id,
        answer=answer.model_dump(),
        question_version=question.version,
        passed=passed,
        feedback=feedback,
    )
    db.add(row)
    if passed:
        profile = accounts.get_profile(db, owner, lock=True)
        progress = _lock_progress(db, owner, question.skill_id)
        old = _signal(progress)
        progress.passed_practice = True
        progress.version += 1
        progress.last_studied_at = datetime.now(UTC)
        if profile and _signal(progress) != old:
            profile.profile_version += 1
    db.flush()
    return Attempt.model_validate(row)


def _owned(db: Session, owner: UUID, plan_id: UUID, *, lock: bool = False) -> LearningPlan:
    query = select(LearningPlan).where(LearningPlan.id == plan_id, LearningPlan.user_id == owner)
    row = db.scalar(query.with_for_update() if lock else query)
    if row is None:
        raise AccountError(404, "PLAN_NOT_FOUND", "找不到该学习计划。")
    return row


def _version(row: LearningPlan, expected: int) -> None:
    if row.version != expected:
        raise AccountError(409, "PLAN_VERSION_CONFLICT", "学习计划已更新，请刷新。")


def get_plan(db: Session, owner: UUID, plan_id: UUID) -> Plan:
    plan = _owned(db, owner, plan_id)
    refs = [
        SnapshotRef(job_id=row.job_id, snapshot_id=row.snapshot_id)
        for row in db.scalars(
            select(LearningPlanJob)
            .where(LearningPlanJob.plan_id == plan.id)
            .order_by(LearningPlanJob.job_id)
        )
    ]
    targets = research_materials.sources(db, owner, "all", refs)
    visible = {str(item.job_id) for item in targets}
    mapped = plan.generation_params.get("_skill_targets", {})
    rows = db.execute(
        select(LearningPlanItem, Skill, LearningProgress)
        .join(Skill, Skill.id == LearningPlanItem.skill_id)
        .outerjoin(
            LearningProgress,
            (LearningProgress.skill_id == Skill.id) & (LearningProgress.user_id == owner),
        )
        .where(LearningPlanItem.plan_id == plan.id)
        .order_by(LearningPlanItem.position)
    )
    work = 0
    items = []
    for item, skill, stored in rows:
        progress = Progress.model_validate(stored) if stored else Progress(skill_id=skill.id)
        if progress.learning_status != "completed":
            work += item.estimated_minutes
        items.append(
            PlanItem(
                skill=SkillInfo.model_validate(skill),
                estimated_minutes=item.estimated_minutes,
                prerequisites=item.prerequisites,
                week=max(1, ceil(work / plan.weekly_minutes)),
                progress=progress,
                goals=skill.guide["goals"],
                target_job_ids=[key for key in mapped.get(str(skill.id), []) if key in visible],
            )
        )
    start = max((plan.confirmed_at or plan.created_at).date(), datetime.now(UTC).date())
    days = max(0, (plan.target_date - start).days + 1)
    weeks = ceil(days / 7)
    return Plan(
        **PlanSummary.model_validate(plan).model_dump(),
        items=items,
        targets=targets,
        direction=plan.generation_params.get("direction"),
        remaining_minutes=work,
        weeks_available=weeks,
        over_budget=work * 7 > days * plan.weekly_minutes,
    )


def list_plans(db: Session, owner: UUID) -> list[PlanSummary]:
    records = db.scalars(
        select(LearningPlan)
        .where(LearningPlan.user_id == owner)
        .order_by(LearningPlan.created_at.desc(), LearningPlan.id)
        .limit(75)
    )
    return [PlanSummary.model_validate(plan) for plan in records]


def create_plan(
    db: Session, owner: UUID, body: PlanCreate, *, parent_id: UUID | None = None
) -> Plan:
    today = datetime.now(UTC).date()
    if not 0 <= (body.target_date - today).days <= 730:
        raise AccountError(422, "INVALID_TARGET_DATE", "目标日期应在今天起两年内。")
    graph = learning_catalog.graph(db, owner, body)
    if not graph.nodes:
        raise AccountError(
            422, "NO_LEARNING_SKILLS", "目标暂无已收录的技能，可选择学习方向或补充 JD。"
        )
    profile = accounts.get_profile(db, owner) if body.include_profile else None
    permitted = set()
    if profile and profile.skills_in_matching:
        permitted.update(
            row.skill_key
            for row in db.scalars(
                resumes.skills_for_user(owner).where(
                    ProfileSkill.allow_matching, ProfileSkill.evidence_type == "resume_supported"
                )
            )
        )
    skill_targets = {
        node.id: {str(proof.job_id) for proof in node.evidence} for node in graph.nodes
    }
    for node in reversed(graph.nodes):
        for parent in node.prerequisites:
            skill_targets[parent].update(skill_targets[node.id])
    parameters = body.model_dump(mode="json")
    parameters["_skill_targets"] = {str(key): sorted(value) for key, value in skill_targets.items()}
    plan = LearningPlan(
        id=uuid4(),
        user_id=owner,
        title=body.title,
        weekly_minutes=body.weekly_minutes,
        target_date=body.target_date,
        generation_params=parameters,
        based_on_profile_version=profile.profile_version if profile else None,
        parent_plan_id=parent_id,
    )
    db.add(plan)
    db.flush()
    entries, _ = learning_catalog.taxonomy(db)
    progress = {
        row.skill_id: row
        for row in db.scalars(select(LearningProgress).where(LearningProgress.user_id == owner))
    }
    for position, node in enumerate(graph.nodes):
        saved = progress.get(node.id)
        minutes = entries[node.id].guide["minutes"]
        if (saved and saved.self_assessment == "proficient") or canonical_skill(node.name)[
            0
        ] in permitted:
            minutes = max(20, minutes // 2)
        db.add(
            LearningPlanItem(
                plan_id=plan.id,
                position=position,
                skill_id=node.id,
                estimated_minutes=minutes,
                prerequisites=[str(key) for key in node.prerequisites],
            )
        )
    db.add_all(
        LearningPlanJob(plan_id=plan.id, job_id=row.job_id, snapshot_id=row.snapshot_id)
        for row in graph.sources
    )
    db.flush()
    return get_plan(db, owner, plan.id)


def update_plan(db: Session, owner: UUID, plan_id: UUID, body: PlanUpdate) -> Plan:
    row = _owned(db, owner, plan_id, lock=True)
    _version(row, body.expected_version)
    if row.status == "archived" or (body.archive and body.confirm):
        raise AccountError(409, "PLAN_NOT_EDITABLE", "当前计划不可编辑。")
    if body.order is not None:
        items = {
            item.skill_id: item
            for item in db.scalars(
                select(LearningPlanItem).where(LearningPlanItem.plan_id == row.id)
            )
        }
        positions = {skill: index for index, skill in enumerate(body.order)}
        if len(positions) != len(body.order) or set(positions) - items.keys():
            raise AccountError(422, "INVALID_PLAN_ITEMS", "计划顺序包含重复或未知的技能。")
        for skill, position in positions.items():
            if any(
                positions.get(UUID(parent), -1) >= position for parent in items[skill].prerequisites
            ):
                raise AccountError(422, "INVALID_PLAN_ORDER", "请将先修知识放在关联技能之前。")
        removed = set(items) - positions.keys()
        if removed:
            db.execute(
                delete(LearningPlanItem).where(
                    LearningPlanItem.plan_id == row.id, LearningPlanItem.skill_id.in_(removed)
                )
            )
        for skill, position in positions.items():
            items[skill].position = position
    if body.title:
        row.title = body.title
    if body.confirm and row.status == "draft":
        row.status = "active"
        row.confirmed_at = datetime.now(UTC)
    if body.archive:
        row.status = "archived"
    row.version += 1
    db.flush()
    return get_plan(db, owner, row.id)


def regenerate(db: Session, owner: UUID, plan_id: UUID, body: Regenerate) -> Plan:
    parent = _owned(db, owner, plan_id, lock=True)
    _version(parent, body.expected_version)
    parameters = {**parent.generation_params, "title": parent.title}
    parameters.pop("_skill_targets", None)
    if body.weekly_minutes:
        parameters["weekly_minutes"] = body.weekly_minutes
    if body.target_date:
        parameters["target_date"] = body.target_date
    return create_plan(db, owner, PlanCreate.model_validate(parameters), parent_id=parent.id)
