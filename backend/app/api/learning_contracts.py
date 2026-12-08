from datetime import date, datetime
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.api.account_contracts import InputModel
from app.api.research_contracts import ResearchSource

type StudyStatus = Literal["not_started", "in_progress", "completed"]
type Assessment = Literal["beginner", "working", "proficient"]
type SkillOrigin = Literal["required", "preferred", "mentioned", "prerequisite", "recommended"]
type Direction = Literal["backend", "frontend", "data", "agent", "infrastructure"]
type Depth = Literal["beginner", "principles", "practice"]
type Note = Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)]
type Short = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class Items[T: BaseModel](BaseModel):
    items: list[T]


class SkillInfo(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    code: str
    category: str
    aliases: list[str]
    version: int


class Guide(BaseModel):
    summary: str
    analogy: str
    goals: list[str]
    example: str
    interview: str
    minutes: int


class Target(InputModel):
    saved_jobs: bool = False
    job_ids: list[UUID] = Field(default_factory=list, max_length=20)
    snapshot_id: UUID | None = None
    report_id: UUID | None = None
    direction: Direction | None = None

    @model_validator(mode="after")
    def one_target(self) -> Self:
        if (
            sum(
                (
                    bool(self.job_ids),
                    self.report_id is not None,
                    self.direction is not None,
                    self.saved_jobs,
                )
            )
            != 1
        ):
            raise ValueError("请选择岗位、收藏、研究报告或学习方向中的一种。")
        if self.snapshot_id is not None and len(self.job_ids) != 1:
            raise ValueError("指定快照时需选择对应的单个岗位。")
        self.job_ids = list(dict.fromkeys(self.job_ids))
        return self


class SkillEvidence(BaseModel):
    evidence_id: UUID
    job_id: UUID
    snapshot_id: UUID
    excerpt: str
    origin: Literal["required", "preferred", "mentioned"]
    char_start: int | None
    char_end: int | None


class Qualification(BaseModel):
    label: str
    evidence: SkillEvidence


class SkillNode(SkillInfo):
    origin: SkillOrigin
    prerequisites: list[UUID]
    evidence: list[SkillEvidence]


class SkillGraph(BaseModel):
    nodes: list[SkillNode]
    sources: list[ResearchSource]
    qualifications: list[Qualification]
    dictionary_version: str


class Resource(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    title: str
    url: str
    provider: str
    resource_type: str
    language: str
    review_status: str
    last_checked_at: datetime


class Progress(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    skill_id: UUID
    learning_status: StudyStatus = "not_started"
    self_assessment: Assessment | None = None
    notes: str = ""
    allow_matching: bool = False
    passed_practice: bool = False
    version: int = 0
    last_studied_at: datetime | None = None


class ProgressChange(InputModel):
    expected_version: int = Field(ge=0)
    learning_status: StudyStatus
    self_assessment: Assessment | None = None
    notes: Note = ""
    allow_matching: bool = False


class Question(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    question_type: Literal["single_choice", "short_answer"]
    prompt: str
    options: list[str]
    version: int


class Answer(InputModel):
    question_version: int = Field(ge=1)
    option: int | None = Field(default=None, ge=0)
    text: Note | None = None


class Attempt(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    question_id: UUID
    question_version: int
    answer: Answer
    passed: bool | None
    feedback: str
    submitted_at: datetime


class SkillDetail(SkillInfo):
    guide: Guide
    prerequisites: list[SkillInfo]
    resources: list[Resource]
    progress: Progress
    related_jobs: list[ResearchSource]
    questions: list[Question]
    recent_attempts: list[Attempt]
    external_tutor: bool


class CurriculumChange(InputModel):
    expected_version: int = Field(ge=1)
    aliases: list[Short] = Field(max_length=16)
    prerequisites: list[UUID] = Field(max_length=8)
    reason: (
        Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=1500)]
        | None
    ) = None


class FeedbackInput(InputModel):
    evidence_id: UUID | None = None
    message: Annotated[str, StringConstraints(strip_whitespace=True, min_length=5, max_length=500)]


class FeedbackTicket(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    skill_id: UUID
    evidence_id: UUID | None
    message: str
    created_at: datetime
    resolved_at: datetime | None


class PlanCreate(Target):
    title: Short = "岗位学习计划"
    weekly_minutes: int = Field(ge=30, le=2400)
    target_date: date
    include_profile: bool = False


class PlanUpdate(InputModel):
    expected_version: int = Field(ge=1)
    order: list[UUID] | None = Field(default=None, min_length=1, max_length=60)
    title: Short | None = None
    confirm: bool = False
    archive: bool = False


class Regenerate(InputModel):
    expected_version: int = Field(ge=1)
    confirmed: Literal[True]
    weekly_minutes: int | None = Field(default=None, ge=30, le=2400)
    target_date: date | None = None


class PlanItem(BaseModel):
    skill: SkillInfo
    estimated_minutes: int
    prerequisites: list[UUID]
    week: int
    progress: Progress
    goals: list[str]
    target_job_ids: list[UUID] = Field(default_factory=list)


class PlanSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    title: str
    status: Literal["draft", "active", "archived"]
    version: int
    weekly_minutes: int
    target_date: date
    parent_plan_id: UUID | None
    created_at: datetime
    confirmed_at: datetime | None


class Plan(PlanSummary):
    items: list[PlanItem]
    targets: list[ResearchSource]
    direction: Direction | None
    remaining_minutes: int
    weeks_available: int
    over_budget: bool


class TutorThread(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    skill_id: UUID
    last_seq: int
    updated_at: datetime


class TutorTurn(InputModel):
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=1000)]
    depth: Depth = "beginner"
    expected_seq: int = Field(ge=0)
    allow_external_model: bool = False


class TutorLine(BaseModel):
    id: int
    role: Literal["user", "assistant"]
    content: str
    depth: Depth
    citations: list[Resource]
    created_at: datetime


class TutorHistory(TutorThread):
    messages: list[TutorLine]
