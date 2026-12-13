from typing import Annotated, Literal
from urllib.parse import urlsplit
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    PositiveInt,
    StringConstraints,
    field_validator,
    model_validator,
)

from app.domain.accounts import Role

type Password = Annotated[str, StringConstraints(min_length=6, max_length=128)]
type Token = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{43}$")]
type ShortText = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)
]
type LongText = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)
]
type Month = Annotated[str, StringConstraints(pattern=r"^(?:19|20|21)[0-9]{2}-(?:0[1-9]|1[0-2])$")]
type ReturnPath = Literal["/settings", "/research", "/learn", "/applications", "/jobs"]
type Education = Literal["associate", "bachelor", "master", "doctorate", "other"]
type Recruitment = Literal["internship", "campus", "experienced", "other"]


class InputModel(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)


class EmailSubmission(InputModel):
    email: EmailStr


class EmailActionSubmission(EmailSubmission):
    next_path: ReturnPath | None = None


class LoginSubmission(InputModel):
    username: (
        Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=254)]
        | None
    ) = None
    email: Literal["admin"] | EmailStr | None = None
    password: Annotated[str, StringConstraints(min_length=1, max_length=128)]

    @model_validator(mode="after")
    def one_identity(self):
        if (self.username is None) == (self.email is None):
            raise ValueError("Provide exactly one login identity")
        return self


class RegistrationAccessSubmission(InputModel):
    passphrase: Annotated[str, StringConstraints(min_length=1, max_length=128)]


class RegistrationAccess(BaseModel):
    registration_token: Token
    expires_in_seconds: int = 600


class UsernameRegistration(InputModel):
    username: Annotated[
        str, StringConstraints(strip_whitespace=True, pattern=r"^[a-zA-Z0-9_\u4e00-\u9fff]{3,32}$")
    ]
    password: Password
    registration_token: Token

    @field_validator("username")
    @classmethod
    def not_reserved(cls, value: str) -> str:
        if value.lower() == "admin":
            raise ValueError("Reserved username")
        return value


class AuthOptions(BaseModel):
    dev_admin_login: bool


class PasswordSubmission(InputModel):
    token: Token
    password: Password


class AccountStatus(BaseModel):
    status: Literal["accepted", "verified", "password_reset", "signed_out", "registered"]


class Me(BaseModel):
    id: UUID
    email: EmailStr | None
    username: str | None = None
    role: Role
    csrf_token: str


class Experience(InputModel):
    kind: Literal["project", "internship", "work", "research", "other"]
    organization: ShortText
    responsibility: ShortText | None = None
    start_month: Month | None = None
    end_month: Month | None = None
    contribution: LongText | None = None

    @model_validator(mode="after")
    def validate_months(self):
        if self.start_month and self.end_month and self.start_month > self.end_month:
            raise ValueError("经历结束月份不得早于开始月份")
        return self


class ResumeFields(InputModel):
    phone: ShortText | None = None
    contact_email: EmailStr | None = None
    current_location: ShortText | None = None
    github_url: Annotated[str, StringConstraints(max_length=500)] | None = None
    gitee_url: Annotated[str, StringConstraints(max_length=500)] | None = None
    education_background: LongText | None = None
    professional_skills: LongText | None = None
    academic_achievements: LongText | None = None
    awards: LongText | None = None
    self_evaluation: LongText | None = None

    @field_validator("github_url", "gitee_url")
    @classmethod
    def repository_url(cls, value: str | None, info):
        if value is None:
            return value
        url = urlsplit(value)
        host = "github.com" if info.field_name == "github_url" else "gitee.com"
        if (
            url.scheme != "https"
            or url.hostname not in {host, "www." + host}
            or url.username
            or url.password
            or url.port not in {None, 443}
        ):
            raise ValueError("请填写对应平台的 HTTPS 地址")
        return value


class ProfileFields(ResumeFields):
    display_name: ShortText | None = None
    school: ShortText | None = None
    education_level: Education | None = None
    major: ShortText | None = None
    graduation_year: Annotated[int, Field(ge=1900, le=2199)] | None = None
    preferred_locations: Annotated[list[ShortText], Field(max_length=20)] = Field(
        default_factory=list
    )
    target_categories: Annotated[list[ShortText], Field(max_length=20)] = Field(
        default_factory=list
    )
    target_recruitment_type: Recruitment | None = None
    target_recruitment_types: Annotated[list[Recruitment], Field(max_length=4)] = Field(
        default_factory=list
    )
    experiences: Annotated[list[Experience], Field(max_length=20)] = Field(default_factory=list)
    experience_summary: LongText | None = None
    skills_in_matching: bool = True
    personalized_matching: bool = True
    collaborative_recommendations: bool = False
    work_experience_months: Annotated[int, Field(ge=0, le=720)] | None = None
    allow_external_resume_processing: bool = False


class ProfileDocument(ProfileFields):
    profile_version: PositiveInt
