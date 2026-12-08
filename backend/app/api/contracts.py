from typing import Literal

from pydantic import BaseModel
from starlette.requests import Request

from app.domain.health import CheckStatus


class ResponseMeta(BaseModel):
    request_id: str


class ResponseEnvelope[T: BaseModel](BaseModel):
    data: T
    meta: ResponseMeta


class ErrorBody(BaseModel):
    code: str
    message: str
    request_id: str
    details: dict[str, object] | None = None


class ErrorEnvelope(BaseModel):
    error: ErrorBody


class Liveness(BaseModel):
    status: Literal["alive"] = "alive"


class Readiness(BaseModel):
    status: Literal["ready"] = "ready"
    checks: dict[str, CheckStatus]


class ServiceStatus(BaseModel):
    service: Literal["careeragent-api"] = "careeragent-api"
    status: Literal["available"] = "available"


def success[T: BaseModel](request: Request, data: T) -> ResponseEnvelope[T]:
    return ResponseEnvelope[T](data=data, meta=ResponseMeta(request_id=request.state.request_id))
