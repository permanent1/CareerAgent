from datetime import date, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.api.account_contracts import InputModel, Password
from app.api.job_contracts import EvidenceLine

type Short = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
type Note = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=1500)]
type FeedbackStatus = Literal["open", "in_review", "resolved", "rejected"]
type FeedbackTarget = Literal["job", "resource", "recommendation", "general"]


class ManagedUser(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    username: str | None
    email: str | None
    role: Literal["user", "admin"]
    status: str
    created_at: datetime
    updated_at: datetime
    last_login_at: datetime | None


class ManagedUserPage(BaseModel):
    items: list[ManagedUser]
    total: int
    page: int
    page_size: int


class EditManagedUser(InputModel):
    expected_updated_at: AwareDatetime
    username: (
        Annotated[
            str,
            StringConstraints(strip_whitespace=True, pattern=r"^[a-zA-Z0-9_\u4e00-\u9fff]{3,32}$"),
        ]
        | None
    ) = None
    password: Password | None = None
    role: Literal["user", "admin"] | None = None
    status: Literal["active", "disabled"] | None = None
    reason: Note


class Reason(InputModel):
    reason: Note


class JobVerification(InputModel):
    job_ids: list[UUID] = Field(min_length=1, max_length=20)
    mode: Literal["mark", "check"] = "check"


class JobVerificationItem(BaseModel):
    job_id: UUID
    status: Literal["verified", "unavailable"]


class JobVerificationResult(BaseModel):
    items: list[JobVerificationItem]


class UserFeedbackInput(InputModel):
    target_type: FeedbackTarget
    target_id: UUID | None = None
    category: Literal["invalid", "incorrect", "quality", "other"]
    message: Note

    @model_validator(mode="after")
    def require_target(self):
        if (self.target_type in {"job", "resource"}) != (self.target_id is not None):
            raise ValueError("请选择要反馈的公开岗位或学习资源。")
        return self


class FeedbackItem(UserFeedbackInput):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    status: FeedbackStatus
    created_at: datetime
    handled_at: datetime | None
    resolution_note: str | None


class FeedbackReview(Reason):
    status: Literal["in_review", "resolved", "rejected"]


class SourceChange(Reason):
    enabled: bool


class SourceItem(BaseModel):
    id: UUID
    name: str
    base_url: str | None
    license_status: str
    enabled: bool
    last_success_at: datetime | None
    last_attempt_at: datetime | None
    latest_status: str | None
    latest_error: str | None


class ReviewedEvidence(EvidenceLine):
    id: UUID
    review_status: str


class JobReview(BaseModel):
    id: UUID
    title: str
    company: str | None
    location: str | None
    snapshot_id: UUID
    last_verified_at: datetime | None
    source_url: str | None
    hidden: bool
    evidence: list[ReviewedEvidence] = Field(default_factory=list)


class JobCorrection(Reason):
    expected_snapshot_id: UUID
    title: Short | None = None
    location: Short | None = None
    hidden: bool | None = None
    evidence_reviews: dict[UUID, Literal["approved", "rejected"]] = Field(
        default_factory=dict, max_length=100
    )


class ResourceReview(Reason):
    status: Literal["approved", "disabled"]
    title: Short | None = None
    url: Annotated[str, StringConstraints(strip_whitespace=True, max_length=2048)] | None = None


class ResourceItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    title: str
    url: str
    provider: str
    review_status: str
    last_checked_at: datetime


class AuditItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    actor_user_id: UUID
    action: str
    target_type: str
    target_id: UUID
    reason: str
    before_summary: dict[str, Any]
    after_summary: dict[str, Any]
    request_id: str
    created_at: datetime


class EventCount(BaseModel):
    day: date
    event_name: str
    event_version: int
    count: int


class OpsDashboard(BaseModel):
    events: list[EventCount]
    failures: dict[str, int]
    queued_runs: int
    alerts: list[str]


class OfficialClick(InputModel):
    job_id: UUID


class DeleteAccount(InputModel):
    password: Annotated[str, StringConstraints(min_length=1, max_length=128)]
    confirmation: Literal["删除我的账户"]


class DeletionStatus(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    status: Literal["pending", "retrying", "completed"]
    attempts: int
    error_code: str | None
    created_at: datetime
    completed_at: datetime | None


class DeletionReceipt(DeletionStatus):
    status_token: str


class AccountExport(BaseModel):
    exported_at: datetime
    version: int = 1
    records: dict[str, list[dict[str, Any]]]
