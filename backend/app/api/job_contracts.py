from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.api.account_contracts import InputModel
from app.domain.recruitment import RecruitmentCategory

type FilterText = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)
]
type JobStatus = Literal[
    "open_confirmed", "closed_confirmed", "unverified", "stale", "suspected_removed"
]
type SourceKind = Literal["source_page", "careers_home", "user_link", "user_text"]


class JobQuery(InputModel):
    q: Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)] = ""
    view: Literal["recommended", "all"] = "recommended"
    sort: Literal["relevance", "verified", "posted", "match"] = "relevance"
    page: Annotated[int, Field(ge=1, le=10_000)] = 1
    page_size: Annotated[int, Field(ge=1, le=50)] = 20
    city: FilterText | None = None
    company: FilterText | None = None
    category: FilterText | None = None
    employment_type: FilterText | None = None
    recruitment_category: RecruitmentCategory | None = None
    degree: FilterText | None = None
    graduation_year: Annotated[int, Field(ge=2000, le=2199)] | None = None
    skill: FilterText | None = None
    posted_since: date | None = None
    verification_status: JobStatus | None = None
    scope: Literal["all", "public", "private"] = "all"


class RecommendationDimension(BaseModel):
    key: str
    label: str
    weight: int
    score: float | None
    explanation: str


class RecommendationScore(BaseModel):
    score: float | None
    available_weight: int
    version: str = "recommendation-v1"
    dimensions: list[RecommendationDimension]
    mode: Literal["hybrid", "itemcf", "content", "quality"] = "quality"
    collaborative_available: bool = False
    reasons: list[str] = Field(default_factory=list)


class JobSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    title: str
    company_name: str | None
    location_text: str | None
    job_category: str | None
    employment_type: str | None
    degree_requirement: str | None
    graduation_year: int | None
    min_experience_months: int | None
    salary_min: Decimal | None
    salary_max: Decimal | None
    salary_currency: str | None
    salary_period: str | None
    description_summary: str | None
    skills: list[str]
    source_name: str
    source_url: str | None
    source_kind: SourceKind
    recruitment_url: str | None
    posted_at: datetime | None
    first_seen_at: datetime
    last_verified_at: datetime | None
    verification_status: JobStatus
    visibility: Literal["public", "private"]
    current_snapshot_id: UUID
    deadline_at: datetime | None
    saved: bool = False
    shared_with_members: bool = False
    recommendation: RecommendationScore | None = None


class EvidenceLine(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    field_name: str
    source_excerpt: str
    char_start: int | None
    char_end: int | None
    extraction_method: str


class JobDetail(JobSummary):
    description: str
    responsibilities: list[str]
    requirements: list[str]
    evidence: list[EvidenceLine]


class CompanyFacet(BaseModel):
    name: str
    count: int = Field(ge=1)


class JobPage(BaseModel):
    items: list[JobSummary]
    total: int
    page: int
    page_size: int
    semantic_status: Literal["active", "keyword_only", "not_requested"]
    personalized: bool = False
    company_facets: list[CompanyFacet] = Field(default_factory=list)


class SnapshotSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    version: int
    fetched_at: datetime
    source_url: str | None


class SnapshotDetail(SnapshotSummary):
    description: str
    responsibilities: list[str]
    requirements: list[str]


class JobChange(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    change_type: str
    detected_at: datetime
    old_snapshot_id: UUID | None
    new_snapshot_id: UUID | None
    diff_summary: dict[str, dict[str, Any]]


class JobHistory(BaseModel):
    versions: list[SnapshotSummary]
    changes: list[JobChange]


class ImportJob(InputModel):
    source_url: Annotated[str, StringConstraints(strip_whitespace=True, max_length=2048)] | None = (
        None
    )
    text: (
        Annotated[str, StringConstraints(strip_whitespace=True, min_length=10, max_length=60_000)]
        | None
    ) = None
    title: (
        Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
        | None
    ) = None
    company_name: (
        Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
        | None
    ) = None
    location_text: (
        Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
        | None
    ) = None

    @model_validator(mode="after")
    def require_text_or_link(self) -> Self:
        if not self.source_url and not self.text:
            raise ValueError("请提供职位链接或 JD 文本")
        return self


class SaveJobSearch(InputModel):
    name: FilterText
    filters: JobQuery


class SavedSearchItem(SaveJobSearch):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    created_at: datetime


class SavedSearchPage(BaseModel):
    items: list[SavedSearchItem]


class DeleteSearch(BaseModel):
    status: Literal["deleted"] = "deleted"
