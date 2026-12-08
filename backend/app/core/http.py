import json
import logging
from datetime import UTC, datetime
from time import perf_counter
from uuid import uuid4

from opentelemetry.trace import Span, SpanKind
from sqlalchemy.exc import SQLAlchemyError
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import MutableHeaders
from starlette.requests import Request
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.api.errors import error_response
from app.core.telemetry import current_traceparent, tracer

logger = logging.getLogger("careeragent.http")
PRODUCT_ROUTES = {
    ("GET", "/api/v1/jobs"): "job_search",
    ("GET", "/api/v1/jobs/{job_id}"): "job_detail_viewed",
    ("GET", "/api/v1/notifications"): "subscription_inbox_opened",
}


def _count_request(scope: Scope, event: str) -> None:
    from app.services.admin import count_event

    factory = scope["app"].state.session_factory
    if factory is not None:
        try:
            with factory.begin() as db:
                count_event(db, event)
        except SQLAlchemyError:
            logger.warning('{"event":"product_count_unavailable"}')


class RequestContextMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        with tracer.start_as_current_span(
            "http.request",
            kind=SpanKind.SERVER,
            record_exception=False,
            set_status_on_exception=False,
        ) as span:
            await self._handle_http(scope, receive, send, span)

    async def _handle_http(self, scope: Scope, receive: Receive, send: Send, span: Span) -> None:
        request_id = str(uuid4())
        state = scope.setdefault("state", {})
        state["request_id"] = request_id
        state["traceparent"] = current_traceparent()
        started_at = perf_counter()
        status_code = 500
        response_started = False
        failure_type = None

        async def send_with_id(message: Message) -> None:
            nonlocal status_code, response_started
            if message["type"] == "http.response.start":
                status_code = message["status"]
                response_started = True
                headers = MutableHeaders(scope=message)
                headers["X-Request-ID"] = request_id
                path = scope["path"]
                if path.startswith(
                    (
                        "/api/v1/auth/",
                        "/api/v1/jobs/",
                        "/api/v1/saved-searches/",
                        "/api/v1/resumes/",
                        "/api/v1/profile/",
                        "/api/v1/research/",
                        "/api/v1/learning/",
                        "/api/v1/saved-jobs",
                        "/api/v1/applications",
                        "/api/v1/subscriptions",
                        "/api/v1/notifications",
                        "/api/v1/feedback",
                        "/api/v1/account/",
                        "/api/v1/admin/",
                    )
                ) or path in {
                    "/api/v1/me",
                    "/api/v1/profile",
                    "/api/v1/jobs",
                    "/api/v1/job-imports",
                    "/api/v1/resumes",
                    "/api/v1/saved-searches",
                }:
                    headers["Cache-Control"] = "no-store"
            await send(message)

        try:
            await self.app(scope, receive, send_with_id)
        except Exception as exc:
            failure_type = type(exc).__name__
            if response_started:
                raise
            response = error_response(
                Request(scope), 500, "INTERNAL_ERROR", "Internal server error"
            )
            await response(scope, receive, send_with_id)
        finally:
            event = {
                "timestamp": datetime.now(UTC).isoformat(),
                "event": "http.request",
                "request_id": request_id,
                "method": scope["method"],
                "route": getattr(scope.get("route"), "path", None),
                "status_code": status_code,
                "duration_ms": round((perf_counter() - started_at) * 1000, 2),
            }
            if failure_type:
                event["error_type"] = failure_type
            span.set_attribute("careeragent.request_id", request_id)
            span.set_attribute("http.request.method", scope["method"])
            span.set_attribute("http.response.status_code", status_code)
            if event["route"]:
                span.set_attribute("http.route", event["route"])
            if span.get_span_context().is_valid:
                event["trace_id"] = f"{span.get_span_context().trace_id:032x}"
            logger.log(logging.ERROR if failure_type else logging.INFO, json.dumps(event))
            product_event = PRODUCT_ROUTES.get((event["method"], event["route"]))
            if status_code == 200 and product_event:
                await run_in_threadpool(_count_request, scope, product_event)
