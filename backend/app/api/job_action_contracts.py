from datetime import date, datetime
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.api.account_contracts import InputModel
from app.api.job_contracts import FilterText
from app.api.research_contracts import ResearchSource

type Stage = Literal[
    "preparing", "submitted", "assessment", "interview", "offer", "rejected", "withdrawn", "closed"
]
type Entry = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
type Notes = Annotated[str, StringConstraints(strip_whitespace=True, max_length=3000)]


class ListItems[T: BaseModel](BaseModel):
    items: list[T]


class JobActionState(BaseModel):
    saved: bool
    can_subscribe: bool = False
    application_id: UUID | None = None
    subscription_id: UUID | None = None


class SavedJobItem(BaseModel):
    job_id: UUID
    created_at: datetime
    job: ResearchSource


class StageNotes(InputModel):
    knowledge_points: Annotated[str, StringConstraints(max_length=10000)] = ""
    interview_questions: Annotated[str, StringConstraints(max_length=10000)] = ""
    coding_questions: Annotated[str, StringConstraints(max_length=10000)] = ""
    reflection: Annotated[str, StringConstraints(max_length=10000)] = ""


class CreateApplication(InputModel):
    job_id: UUID | None = None
    manual_company_name: Entry | None = None
    manual_job_title: Entry | None = None
    stage: Stage = "preparing"
    applied_on: date | None = None
    next_action_at: AwareDatetime | None = None
    notes: Notes = ""
    stage_notes: dict[Stage, StageNotes] = Field(default_factory=dict, max_length=8)

    @model_validator(mode="after")
    def validate_source(self) -> Self:
        if self.job_id is not None and (
            self.manual_company_name is not None or self.manual_job_title is not None
        ):
            raise ValueError("站内岗位与站外记录只能选择一种来源。")
        if self.job_id is None and (not self.manual_company_name or not self.manual_job_title):
            raise ValueError("请填写站外岗位的企业和职位名称。")
        return self


class UpdateApplication(InputModel):
    expected_version: int = Field(ge=1)
    stage: Stage | None = None
    applied_on: date | None = None
    next_action_at: AwareDatetime | None = None
    notes: Notes | None = None
    is_archived: bool | None = None
    manual_company_name: Entry | None = None
    manual_job_title: Entry | None = None
    change_note: Notes | None = None
    stage_notes: dict[Stage, StageNotes] = Field(default_factory=dict, max_length=8)


class ApplicationHistory(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    seq: int
    from_stage: Stage | None
    to_stage: Stage
    changed_at: datetime
    note: str | None


class ApplicationItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    job_id: UUID | None
    manual_company_name: str | None
    manual_job_title: str | None
    stage: Stage
    applied_on: date | None
    next_action_at: datetime | None
    notes: str
    is_archived: bool
    version: int
    created_at: datetime
    updated_at: datetime
    job: ResearchSource | None = None
    recruitment_url: str | None = None
    history: list[ApplicationHistory] = Field(default_factory=list)
    stage_notes: dict[Stage, StageNotes] = Field(default_factory=dict)


type Frequency = Literal["instant", "daily"]


class CreateSubscription(InputModel):
    name: FilterText | None = None
    target_job_id: UUID | None = None
    company: FilterText | None = None
    city: FilterText | None = None
    category: FilterText | None = None
    skill: FilterText | None = None
    frequency: Frequency = "instant"

    @model_validator(mode="after")
    def narrow_scope(self) -> Self:
        filters = any((self.company, self.city, self.category, self.skill))
        if bool(self.target_job_id) == filters:
            raise ValueError("请选择单个岗位，或填写至少一项筛选条件。")
        return self


class UpdateSubscription(InputModel):
    frequency: Frequency | None = None
    enabled: bool | None = None


class SubscriptionItem(CreateSubscription):
    id: UUID
    enabled: bool
    created_at: datetime
    job: ResearchSource | None = None


class Notice(BaseModel):
    id: UUID
    job_id: UUID
    snapshot_id: UUID
    title: str
    company: str | None
    source_url: str
    change_type: str
    detected_at: datetime
    available_at: datetime
    read_at: datetime | None
    changed_fields: list[str]


class Inbox(ListItems[Notice]):
    unread_count: int


class MarkRead(InputModel):
    read: bool


class Removed(BaseModel):
    status: Literal["removed"] = "removed"
