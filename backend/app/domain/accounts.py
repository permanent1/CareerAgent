from dataclasses import dataclass
from typing import Literal
from uuid import UUID

type Role = Literal["user", "admin"]
type ActionPurpose = Literal["email_verify", "password_reset"]
RESUME_CONSENT = "external_resume_processing"
RESUME_CONSENT_VERSION = "1"
DEV_ADMIN_EMAIL = "admin@careeragent.example.com"


@dataclass(frozen=True, slots=True)
class Principal:
    user_id: UUID
    email: str | None
    role: Role
    session_id: UUID
    username: str | None = None


class AccountError(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
