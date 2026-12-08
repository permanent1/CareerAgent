from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from sqlalchemy import create_engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import sessionmaker
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import JSONResponse

from app.api.account_routes import account_router
from app.api.admin_routes import router as admin_router
from app.api.errors import error_response, handle_http_error, handle_validation_error
from app.api.job_action_routes import router as job_action_router
from app.api.job_routes import job_router
from app.api.learning_routes import router as learning_router
from app.api.research_routes import router as research_router
from app.api.resume_routes import router as resume_router
from app.api.routes import api_router, health_router
from app.core.config import Settings
from app.core.http import RequestContextMiddleware
from app.domain.accounts import AccountError


async def handle_account_error(request: Request, exc: AccountError) -> JSONResponse:
    return error_response(request, exc.status, exc.code, exc.message)


async def handle_database_error(request: Request, _exc: OperationalError) -> JSONResponse:
    return error_response(request, 503, "DATABASE_UNAVAILABLE", "服务暂不可用。")


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    expose_docs = settings.app_env in {"development", "test"}
    engine = (
        create_engine(
            settings.database_url.get_secret_value(),
            pool_pre_ping=True,
            connect_args={"connect_timeout": settings.health_timeout_seconds},
        )
        if settings.database_url
        else None
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        try:
            yield
        finally:
            if engine is not None:
                engine.dispose()

    app = FastAPI(
        title="CareerAgent API",
        version="0.1.0",
        docs_url="/docs" if expose_docs else None,
        redoc_url=None,
        openapi_url="/openapi.json" if expose_docs else None,
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.session_factory = sessionmaker(engine) if engine is not None else None
    app.add_middleware(RequestContextMiddleware)
    app.add_exception_handler(HTTPException, handle_http_error)
    app.add_exception_handler(RequestValidationError, handle_validation_error)
    app.add_exception_handler(AccountError, handle_account_error)
    app.add_exception_handler(OperationalError, handle_database_error)
    app.include_router(api_router)
    app.include_router(account_router)
    app.include_router(admin_router)
    app.include_router(job_router)
    app.include_router(job_action_router)
    app.include_router(resume_router)
    app.include_router(research_router)
    app.include_router(learning_router)
    app.include_router(health_router)
    return app
