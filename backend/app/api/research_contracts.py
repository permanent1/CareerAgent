from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, Field, StringConstraints, field_validator

from app.api.account_contracts import InputModel
from app.api.job_contracts import FilterText, JobStatus
from app.api.resume_contracts import ConditionCheck, SkillCheck
from app.domain.research import ResearchStage, RunStatus


class RuntimeCheckRequest(InputModel):
    kind: Literal["runtime_check"]


type ResearchQuestion = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=5, max_length=4000)
]


class ResearchRequest(InputModel):
    kind: Literal["research"] = "research"
    question: ResearchQuestion
    job_ids: Annotated[list[UUID], Field(max_length=50)] = Field(default_factory=list)
    companies: Annotated[list[FilterText], Field(max_length=8)] = Field(default_factory=list)
    keyword: FilterText | None = None
    city: FilterText | None = None
    scope: Literal["all", "public"] = "all"
    include_profile: bool = False
    allow_external_model: bool = False
    allow_model_synthesis: bool = False
    requested_output: Literal["career_report", "job_comparison", "skill_gap"] = "career_report"

    @field_validator("job_ids", "companies")
    @classmethod
    def unique_values[T](cls, values: list[T]) -> list[T]:
        return list(dict.fromkeys(values))


type CreateResearchRun = RuntimeCheckRequest | ResearchRequest


class ResearchRunAccepted(BaseModel):
    run_id: UUID
    status: RunStatus
    status_url: str
    events_url: str


class ResearchRunSummary(ResearchRunAccepted):
    kind: Literal["runtime_check", "research", "resume_parse"]
    question: str | None = None
    parent_run_id: UUID | None = None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    cancel_requested_at: datetime | None
    deadline_at: datetime
    error_code: str | None
    last_event_id: int
    report_id: UUID | None = None


class ResearchRuns(BaseModel):
    items: list[ResearchRunSummary]


class ResearchRuntimeOptions(BaseModel):
    runtime_check_enabled: bool
    model_planning_enabled: bool = False
    sample_limit: int = 20


class ResearchEvent(BaseModel):
    run_id: UUID
    seq: int
    type: str
    task_id: str | None = None
    status: RunStatus
    message: str
    error_code: str | None = None
    stage: ResearchStage | None = None
    count: int | None = None
    timestamp: datetime


class SnapshotRef(BaseModel):
    job_id: UUID
    snapshot_id: UUID


class ResearchSource(SnapshotRef):
    company: str | None
    title: str
    location: str | None
    source_url: str | None
    snapshot_version: int
    captured_at: datetime
    last_verified_at: datetime | None
    verification_status: JobStatus


class ResearchSources(BaseModel):
    items: list[ResearchSource]


class ResearchEvidence(SnapshotRef):
    id: UUID
    field: str
    excerpt: str = Field(min_length=1, max_length=2000)


class ResearchFinding(BaseModel):
    key: str
    kind: Literal["source_fact", "derived_inference", "learning_recommendation"]
    text: str
    evidence_ids: list[UUID] = Field(default_factory=list)


class ResearchSkills(BaseModel):
    skill: str
    job_count: int
    company_count: int
    evidence_ids: list[UUID]


class ResearchMatch(SnapshotRef):
    eligibility: Literal["eligible", "ineligible", "unknown"]
    conditions: list[ConditionCheck]
    gaps: list[str]
    skills: list[SkillCheck] = Field(default_factory=list)


class DecisionNote(BaseModel):
    text: str = Field(min_length=5, max_length=900)
    evidence_ids: list[UUID] = Field(min_length=1, max_length=12)


class ResearchNarrative(BaseModel):
    answer: DecisionNote
    tradeoffs: list[DecisionNote] = Field(default_factory=list, max_length=4)


class JobDecision(SnapshotRef):
    priority: int = Field(ge=1)
    recommendation: Literal[
        "apply_now", "verify_first", "prepare_first", "deprioritize", "compare_only"
    ]
    rationale: str
    recruitment_category: str | None = None
    degree: str | None = None
    graduation_year: int | None = None
    salary: str | None = None
    deadline_at: datetime | None = None
    mentioned_skills: list[str]
    supported_skills: list[str]
    missing_evidence: list[str]
    requirement_notes: list[str] = Field(default_factory=list)
    blockers: list[str]
    questions: list[str]
    evidence_ids: list[UUID]


class PreparationAction(BaseModel):
    priority: Literal["P0", "P1", "P2"]
    category: Literal["verify", "resume_evidence", "practice", "apply"]
    title: str
    when: str
    task: str
    deliverable: str
    done_when: str
    job_ids: list[UUID]
    evidence_ids: list[UUID]


class SkillPriority(BaseModel):
    skill: str
    job_count: int
    missing_evidence_count: int | None = None
    job_ids: list[UUID]
    evidence_ids: list[UUID]


class CareerDecision(BaseModel):
    version: Literal["decision-v2"] = "decision-v2"
    focus: Literal["career_report", "job_comparison", "skill_gap"]
    profile_used: bool
    summary: str
    jobs: list[JobDecision]
    skill_priorities: list[SkillPriority]
    actions: list[PreparationAction]
    synthesis_mode: Literal["local", "model", "fallback"] = "local"
    narrative: ResearchNarrative | None = None


class ReportBody(BaseModel):
    requested_companies: list[str]
    keyword: str | None
    city: str | None
    scope: Literal["all", "public"]
    sample_limit: int
    sources: list[ResearchSource]
    evidence: list[ResearchEvidence]
    findings: list[ResearchFinding]
    skills: list[ResearchSkills]
    matches: list[ResearchMatch]
    limitations: list[str]
    profile_version: int | None = None
    decision: CareerDecision | None = None


class ResearchReportDocument(ReportBody):
    id: UUID
    run_id: UUID
    question: str
    title: str
    summary: str
    generated_at: datetime
    graph_version: str
    prompt_version: str
    model_id: str | None


class QuickQuestion(InputModel):
    job_id: UUID
    question: ResearchQuestion


class QuickAnswer(BaseModel):
    source: ResearchSource
    evidence: list[ResearchEvidence]
    findings: list[ResearchFinding]
    limitations: list[str]
