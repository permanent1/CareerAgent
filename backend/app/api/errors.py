from collections.abc import Mapping
from http import HTTPStatus

from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import JSONResponse

from app.api.contracts import ErrorBody, ErrorEnvelope

HTTP_ERROR_CODES = {
    400: "BAD_REQUEST",
    401: "UNAUTHENTICATED",
    403: "FORBIDDEN",
    404: "NOT_FOUND",
    405: "METHOD_NOT_ALLOWED",
    409: "CONFLICT",
    422: "VALIDATION_ERROR",
    429: "RATE_LIMITED",
    503: "SERVICE_UNAVAILABLE",
}


def error_response(
    request: Request,
    status: int,
    code: str,
    message: str,
    *,
    details: dict[str, object] | None = None,
    headers: Mapping[str, str] | None = None,
) -> JSONResponse:
    payload = ErrorEnvelope(
        error=ErrorBody(
            code=code, message=message, request_id=request.state.request_id, details=details
        )
    )
    return JSONResponse(
        payload.model_dump(mode="json", exclude_none=True), status_code=status, headers=headers
    )


async def handle_http_error(request: Request, exc: HTTPException) -> JSONResponse:
    status = exc.status_code
    try:
        message = HTTPStatus(status).phrase
    except ValueError:
        message = "Request failed"
    return error_response(
        request, status, HTTP_ERROR_CODES.get(status, "HTTP_ERROR"), message, headers=exc.headers
    )


async def handle_validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
    errors = [{"location": item["loc"], "type": item["type"]} for item in exc.errors()]
    return error_response(
        request, 422, "VALIDATION_ERROR", "Invalid request", details={"fields": errors}
    )
