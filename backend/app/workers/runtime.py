import asyncio
import json
import logging
import os
import signal
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from time import monotonic
from typing import Any
from uuid import UUID, uuid4

import httpx
from arq.connections import ArqRedis, RedisSettings, create_pool
from arq.worker import Worker
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from opentelemetry.trace import SpanKind, get_current_span
from psycopg import OperationalError as PsycopgError
from redis.exceptions import RedisError
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker

from app.agent_engine import checkpoints, research_graph, runtime_check
from app.api.research_contracts import ReportBody
from app.core.config import Settings
from app.core.telemetry import trace_context, tracer
from app.db.engine import create_database_engine
from app.domain.research import (
    CHECK_GRAPH_VERSION,
    CHECK_WORKFLOW,
    RESEARCH_GRAPH_VERSION,
    RESEARCH_QUEUE,
    RESEARCH_WORKFLOW,
    RESUME_GRAPH_VERSION,
    RESUME_WORKFLOW,
    ModelFailure,
    RunInterrupted,
    RunQueue,
    TerminalStatus,
)
from app.integrations.llm_gateway import ModelGateway
from app.services import research
from app.services.account_data import process_due
from app.services.job_notifications import publish
from app.workers.job_ingestion import refresh_approved_feed

logger = logging.getLogger("careeragent.runtime")


def encode_job(value: dict[str, Any]) -> bytes:
    def encode_result(value: object) -> str:
        # arq still builds an error result on duplicate expired deliveries even with keep_result=0.
        if isinstance(value, Exception):
            return type(value).__name__
        raise TypeError(f"Unsupported queue value: {type(value).__name__}")

    return json.dumps(value, separators=(",", ":"), default=encode_result).encode()


def redis_settings(settings: Settings) -> RedisSettings:
    if settings.redis_url is None:
        raise RuntimeError("Set REDIS_URL for the research runtime.")
    config = RedisSettings.from_dsn(settings.redis_url.get_secret_value())
    config.conn_retries = 0
    return config


def trace(
    claim: research.Claim, event: str, *, task_id: str | None = None, code: str | None = None
) -> None:
    record = {
        "event": event,
        "timestamp": datetime.now(UTC).isoformat(),
        "request_id": claim.request_id,
        "run_id": str(claim.run_id),
    }
    if task_id:
        record["task_id"] = task_id
    if code:
        record["error_code"] = code
    context = get_current_span().get_span_context()
    if context.is_valid:
        record["trace_id"] = f"{context.trace_id:032x}"
    logger.info(json.dumps(record))


async def run_delivery(ctx: dict[str, Any], run_id: str, generation: int) -> None:
    settings: Settings = ctx["settings"]
    factory: sessionmaker[Session] = ctx["factory"]
    identifier = UUID(run_id)

    async def database(action, *args, **kwargs):
        def call():
            with factory() as db:
                return action(db, *args, **kwargs)

        return await asyncio.to_thread(call)

    if not await database(research.current_delivery, identifier, generation):
        return

    async with checkpoints.connection(settings) as conn:
        # Fence graph writes on the same physical connection used by the PostgreSQL saver.
        result = await (
            await conn.execute(
                "SELECT pg_try_advisory_lock(hashtextextended(%s, 501)) AS acquired", (run_id,)
            )
        ).fetchone()
        if not result or not result["acquired"]:
            return
        claim = await database(
            research.claim_run, settings, identifier, generation, ctx["worker_id"]
        )
        if claim is None:
            return
        with tracer.start_as_current_span(
            "research.run",
            context=trace_context(claim.traceparent),
            kind=SpanKind.CONSUMER,
            attributes={
                "careeragent.request_id": claim.request_id,
                "careeragent.run_id": run_id,
                "careeragent.delivery_generation": generation,
            },
            record_exception=False,
            set_status_on_exception=False,
        ):
            trace(claim, "research.worker_claimed")
            await _execute_claim(settings, claim, checkpoints.saver(conn), database, factory)


async def _execute_claim(
    settings: Settings,
    claim: research.Claim,
    saver: AsyncPostgresSaver,
    database: Callable[..., Awaitable[Any]],
    factory: sessionmaker[Session],
) -> None:
    async def execute_step(task_id: str) -> None:
        with tracer.start_as_current_span(
            "research.task",
            attributes={"careeragent.task_id": task_id},
            record_exception=False,
            set_status_on_exception=False,
        ):
            if await database(research.step, claim, task_id):
                trace(claim, "research.task_started", task_id=task_id)
                await asyncio.sleep(settings.research_check_step_seconds)
                await database(research.step, claim, task_id, complete=True)
                trace(claim, "research.task_completed", task_id=task_id)

    async def heartbeat() -> None:
        while True:
            await asyncio.sleep(min(settings.research_lease_seconds / 3, 2))
            await database(research.heartbeat, settings, claim)

    async def finish(
        status: TerminalStatus,
        code: str | None = None,
        report: ReportBody | None = None,
        model_id: str | None = None,
    ) -> None:
        try:
            try:
                status, code = await database(
                    research.finish_claim, claim, status, code, report=report, model_id=model_id
                )
            except ModelFailure as exc:
                status, code = await database(research.finish_claim, claim, "failed", exc.code)
            get_current_span().set_attribute("careeragent.run_status", status)
            trace(claim, f"research.run_{status}", code=code)
        except RunInterrupted:
            trace(claim, "research.claim_released")

    supported = {
        CHECK_WORKFLOW: CHECK_GRAPH_VERSION,
        RESEARCH_WORKFLOW: RESEARCH_GRAPH_VERSION,
        RESUME_WORKFLOW: RESUME_GRAPH_VERSION,
    }
    legacy_research = claim.workflow == RESEARCH_WORKFLOW and claim.graph_version in {
        "career-research-v1",
        "career-research-v2",
    }
    if supported.get(claim.workflow) != claim.graph_version and not legacy_research:
        await finish("failed", "WORKFLOW_VERSION_UNAVAILABLE")
        return

    async def execute():
        if claim.workflow == CHECK_WORKFLOW:
            await runtime_check.execute(saver, str(claim.run_id), execute_step)
            return None, None
        async with httpx.AsyncClient(trust_env=False, timeout=settings.llm_timeout_seconds) as http:
            if claim.workflow == RESUME_WORKFLOW:
                from app.services.resume_ai import execute as parse_resume

                resume_settings = settings.model_copy(
                    update={
                        "llm_timeout_seconds": settings.resume_model_timeout_seconds,
                    }
                )
                async with httpx.AsyncClient(
                    trust_env=False, timeout=settings.resume_model_timeout_seconds
                ) as resume_http:
                    return await parse_resume(
                        settings,
                        claim,
                        database,
                        ModelGateway(resume_settings, factory, resume_http),
                    )
            return await research_graph.execute(
                settings, claim, saver, database, ModelGateway(settings, factory, http)
            )

    graph = asyncio.create_task(execute())
    pulse = asyncio.create_task(heartbeat())
    try:
        try:
            async with asyncio.timeout((claim.deadline - datetime.now(UTC)).total_seconds()):
                done, _ = await asyncio.wait((graph, pulse), return_when=asyncio.FIRST_COMPLETED)
                for task in done:
                    task.result()
        finally:
            for task in (graph, pulse):
                task.cancel()
            await asyncio.gather(graph, pulse, return_exceptions=True)
    except (OperationalError, PsycopgError):
        trace(claim, "research.database_interrupted", code="DATABASE_UNAVAILABLE")
    except TimeoutError:
        await finish("failed", "RUN_TIMEOUT")
    except RunInterrupted:
        await finish("failed", "RUN_INTERRUPTED")
    except ModelFailure as exc:
        exceeded = exc.code in {"MODEL_BUDGET_EXCEEDED", "RESEARCH_TOOL_BUDGET_EXCEEDED"}
        await finish("budget_exceeded" if exceeded else "failed", exc.code)
    except Exception:
        await finish("failed", "WORKFLOW_EXECUTION_FAILED")
    else:
        report, model_id = graph.result()
        await finish("succeeded", report=report, model_id=model_id)


def build_worker(
    settings: Settings, factory: sessionmaker[Session], *, burst: bool = False
) -> Worker:
    return Worker(
        functions=[run_delivery],
        queue_name=RESEARCH_QUEUE,
        redis_settings=redis_settings(settings),
        job_serializer=encode_job,
        job_deserializer=json.loads,
        burst=burst,
        max_jobs=settings.research_worker_concurrency,
        max_tries=1,
        retry_jobs=False,
        keep_result=0,
        job_timeout=settings.research_max_runtime_seconds + 30,
        # arq's signal-free cleanup otherwise references SIGUSR1, which Windows lacks.
        handle_signals=os.name == "nt" or not burst,
        ctx={"settings": settings, "factory": factory, "worker_id": uuid4().hex},
    )


async def dispatch_once(factory: sessionmaker[Session], redis: ArqRedis) -> None:
    def take():
        with factory() as db:
            return research.claim_dispatches(db)

    def report(item: research.Dispatch, success: bool) -> None:
        with factory() as db:
            research.dispatch_result(db, item, success)

    async def send(item: research.Dispatch) -> None:
        with tracer.start_as_current_span(
            "research.enqueue",
            context=trace_context(item.traceparent),
            kind=SpanKind.PRODUCER,
            attributes={
                "careeragent.request_id": item.request_id,
                "careeragent.run_id": str(item.run_id),
                "messaging.destination.name": item.queue,
                "careeragent.delivery_generation": item.generation,
            },
            record_exception=False,
            set_status_on_exception=False,
        ) as span:
            try:
                async with asyncio.timeout(4):
                    await redis.enqueue_job(
                        "run_delivery",
                        str(item.run_id),
                        item.generation,
                        _job_id=item.event_key,
                        _queue_name=item.queue,
                    )
            except (RedisError, TimeoutError, OSError):
                span.set_attribute("error.type", "QUEUE_UNAVAILABLE")
                await asyncio.to_thread(report, item, False)
                logger.warning(
                    '{"event":"research.dispatch_unavailable","error_code":"QUEUE_UNAVAILABLE"}'
                )
            else:
                # A None response means this exact delivery ID already exists in Redis.
                await asyncio.to_thread(report, item, True)

    await asyncio.gather(*(send(item) for item in await asyncio.to_thread(take)))


async def run_scheduler(settings: Settings, factory: sessionmaker[Session]) -> None:
    queue_config = redis_settings(settings)
    redis: ArqRedis | None = None
    next_source_check = 0.0

    def recover() -> None:
        with factory() as db:
            research.recover(db, settings)
            publish(db)

    try:
        while True:
            try:
                await asyncio.to_thread(recover)
                await asyncio.to_thread(process_due, factory, settings)
                if redis is None:
                    async with asyncio.timeout(4):
                        redis = await create_pool(
                            queue_config, job_serializer=encode_job, job_deserializer=json.loads
                        )
                await dispatch_once(factory, redis)
                if settings.job_feed_file and monotonic() >= next_source_check:
                    await redis.enqueue_job(
                        "refresh_approved_feed",
                        _queue_name=RunQueue.INGESTION.value,
                        _job_id="careeragent-approved-job-feed",
                        _expires=300,
                    )
                    next_source_check = monotonic() + 60
            except (OperationalError, RedisError, TimeoutError, OSError):
                logger.warning(
                    '{"event":"research.scheduler_retry","error_code":"DEPENDENCY_UNAVAILABLE"}'
                )
            await asyncio.sleep(settings.research_scheduler_interval_seconds)
    finally:
        if redis is not None:
            await redis.aclose()


async def run(role: str, settings: Settings) -> None:
    if role == "init-checkpoints":
        await checkpoints.initialize(settings)
        return
    if settings.database_url is None:
        raise RuntimeError("Set DATABASE_URL for the research runtime.")
    engine = create_database_engine(
        settings.database_url.get_secret_value(), settings.health_timeout_seconds
    )
    try:
        factory = sessionmaker(engine)
        if role == "scheduler":
            await run_scheduler(settings, factory)
        else:
            if role == "ingestion-worker":
                worker = Worker(
                    functions=[refresh_approved_feed],
                    queue_name=RunQueue.INGESTION.value,
                    redis_settings=redis_settings(settings),
                    job_serializer=encode_job,
                    job_deserializer=json.loads,
                    max_jobs=1,
                    keep_result=0,
                    max_tries=1,
                    retry_jobs=False,
                    job_timeout=180,
                    ctx={"settings": settings, "engine": engine},
                )
            else:
                await checkpoints.check_initialized(settings)
                worker = build_worker(settings, factory)
            try:
                await worker.async_run()
            except asyncio.CancelledError:
                if os.name == "nt":
                    worker.handle_sig(signal.SIGTERM)
                raise
            finally:
                await worker.close()
    finally:
        engine.dispose()
