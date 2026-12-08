from fastapi import APIRouter, Request
from starlette.responses import JSONResponse

from app.api.contracts import (
    ErrorEnvelope,
    Liveness,
    Readiness,
    ResponseEnvelope,
    ServiceStatus,
    success,
)
from app.api.errors import error_response
from app.services.health import check_dependencies

health_router = APIRouter(prefix="/health", tags=["Health"])
api_router = APIRouter(prefix="/api/v1", tags=["Service"])


@health_router.get(
    "/live", response_model=ResponseEnvelope[Liveness], responses={500: {"model": ErrorEnvelope}}
)
def liveness(request: Request) -> ResponseEnvelope[Liveness]:
    return success(request, Liveness())


@health_router.get(
    "/ready",
    response_model=ResponseEnvelope[Readiness],
    responses={503: {"model": ErrorEnvelope}, 500: {"model": ErrorEnvelope}},
)
def readiness(request: Request) -> ResponseEnvelope[Readiness] | JSONResponse:
    checks = check_dependencies(request.app.state.settings)
    if any(status != "ok" for status in checks.values()):
        return error_response(
            request,
            503,
            "DEPENDENCY_UNAVAILABLE",
            "Service dependencies unavailable",
            details={"checks": checks},
        )
    return success(request, Readiness(checks=checks))


@api_router.get(
    "/status",
    response_model=ResponseEnvelope[ServiceStatus],
    responses={500: {"model": ErrorEnvelope}},
)
def service_status(request: Request) -> ResponseEnvelope[ServiceStatus]:
    return success(request, ServiceStatus())
