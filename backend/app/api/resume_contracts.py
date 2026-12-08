from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, PositiveInt, StringConstraints

from app.api.account_contracts import Education, Experience, InputModel, ResumeFields, ShortText

type EvidenceType = Literal[
    "self_reported", "resume_supported", "practice_completed", "externally_verified"
]
type Eligibility = Literal["eligible", "ineligible", "unknown"]


class ResumeText(InputModel):
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=5, max_length=60_000)]


class ResumePreview(ResumeFields):
    display_name: ShortText | None = None
    school: ShortText | None = None
    major: ShortText | None = None
    education_level: Education | None = None
    graduation_year: Annotated[int, Field(ge=1900, le=2199)] | None = None
    work_experience_months: Annotated[int, Field(ge=0, le=720)] | None = None
    experiences: Annotated[list[Experience], Field(max_length=20)] = Field(default_factory=list)
    skills: Annotated[list[ShortText], Field(max_length=40)] = Field(default_factory=list)


class ResumeConfirm(InputModel):
    profile_version: PositiveInt
    preview: ResumePreview


class ResumeSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    file_name: str
    mime_type: str
    file_size_bytes: int
    parse_status: Literal["draft", "confirmed", "deleting"]
    created_at: datetime
    confirmed_at: datetime | None


class ResumeDetail(ResumeSummary):
    preview: ResumePreview
    parse_run_id: UUID | None = None
    discarded_fields: list[str] = Field(default_factory=list)


class ResumeAIRequest(InputModel):
    allow_external_model: Literal[True]


class ResumeList(BaseModel):
    items: list[ResumeSummary]


class MutationResult(BaseModel):
    status: Literal["deleted"] = "deleted"


class SkillSubmission(InputModel):
    name: ShortText


class PersonalSkill(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    skill_name: str
    evidence_type: EvidenceType
    source_resume_id: UUID | None


class PersonalSkills(BaseModel):
    items: list[PersonalSkill]


class ConditionCheck(BaseModel):
    field: str
    label: str
    status: Eligibility
    jd_excerpt: str | None
    profile_evidence: str | None


class ExperienceEvidence(BaseModel):
    organization: str
    excerpt: str


class SkillCheck(BaseModel):
    name: str
    source: EvidenceType | None
    jd_excerpt: str | None
    experience_evidence: ExperienceEvidence | None = None


class MatchResult(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    job_id: UUID
    snapshot_id: UUID
    profile_version: int
    eligibility: Eligibility
    match_score: float | None
    reasons: list[ConditionCheck]
    skills: list[SkillCheck]
    skill_gaps: list[str]
    model_version: str
    calculated_at: datetime


class MatchHistory(BaseModel):
    items: list[MatchResult]
