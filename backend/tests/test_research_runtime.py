import asyncio
import json
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import httpx
import pytest
from arq.connections import create_pool
from fastapi.testclient import TestClient
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.trace import get_current_span
from pydantic import BaseModel
from redis.exceptions import ConnectionError as RedisConnectionError
from sqlalchemy import delete, select
from sqlalchemy.orm import sessionmaker

from app.agent_engine import checkpoints
from app.core.config import Settings
from app.core.telemetry import current_traceparent, trace_context
from app.db.accounts import User
from app.db.engine import create_database_engine
from app.db.research import EnqueueOutbox, ModelUsage, QuotaReservation, ResearchRun, ResearchTask
from app.domain.research import RESEARCH_QUEUE, ModelFailure
from app.integrations.llm_gateway import ModelGateway
from app.main import create_app
from app.services import research
from app.services.accounts import passwords
from app.workers.runtime import (
    build_worker,
    dispatch_once,
    encode_job,
    redis_settings,
    run_delivery,
)

RUNS = "/api/v1/research/runs"
CHECK = {"kind": "runtime_check"}
PASSWORD = "research-runtime-test-only"


def run_async(coro):
    with asyncio.Runner(
        loop_factory=asyncio.SelectorEventLoop if os.name == "nt" else None
    ) as runner:
        return runner.run(coro)


@pytest.fixture
def runtime():
    url = os.getenv("CAREERAGENT_TEST_DATABASE_URL")
    if not url:
        pytest.skip(
            "Set CAREERAGENT_TEST_DATABASE_URL to a migrated disposable PostgreSQL database"
        )
    settings = Settings(
        _env_file=None,
        app_env="test",
        database_url=url,
        redis_url=os.getenv("CAREERAGENT_TEST_REDIS_URL"),
        research_runtime_check_enabled=True,
        research_daily_run_limit=1,
        research_lease_seconds=3,
        research_check_step_seconds=0.4,
        research_max_runtime_seconds=25,
    )
    engine = create_database_engine(url, 4)
    factory = sessionmaker(engine)
    addresses = [f"{uuid4().hex}@example.com" for _ in range(2)]
    try:
        account_ids = []
        with factory.begin() as db:
            for email in addresses:
                user = User(
                    id=uuid4(),
                    email=email,
                    password_hash=passwords.hash(PASSWORD),
                    email_verified_at=datetime.now(UTC),
                    role="user",
                    status="active",
                )
                db.add(user)
                account_ids.append(user.id)
        with TestClient(create_app(settings)) as client, TestClient(create_app(settings)) as other:
            headers = []
            for browser, address in zip((client, other), addresses, strict=True):
                response = browser.post(
                    "/api/v1/auth/login", json={"email": address, "password": PASSWORD}
                )
                assert response.status_code == 200, response.json()
                headers.append({"X-CSRF-Token": response.json()["data"]["csrf_token"]})
            yield settings, factory, client, headers[0], other, headers[1], account_ids[0]
    finally:
        with factory.begin() as db:
            db.execute(delete(User).where(User.email.in_(addresses)))
        engine.dispose()


def payloads(response: httpx.Response) -> list[dict]:
    assert response.status_code == 200, response.text
    return [
        json.loads(line.removeprefix("data: "))
        for line in response.text.splitlines()
        if line.startswith("data: ")
    ]


def state(client: TestClient, run_id: str) -> dict:
    response = client.get(f"{RUNS}/{run_id}")
    assert response.status_code == 200, response.json()
    return response.json()["data"]


def test_outbox_and_worker_share_the_originating_trace(runtime):
    settings, factory, _, _, _, _, owner = runtime
    provider = TracerProvider(shutdown_on_exit=False)
    try:
        with provider.get_tracer("runtime-test").start_as_current_span("http.request") as origin:
            with factory() as db:
                run = research.create(
                    db,
                    settings,
                    owner,
                    "request-trace-test",
                    "trace-check",
                    traceparent=current_traceparent(),
                )
            origin_context = origin.get_span_context()
        with factory() as db:
            dispatch = next(
                item for item in research.claim_dispatches(db) if item.run_id == run.run_id
            )
        with factory() as db:
            claim = research.claim_run(db, settings, run.run_id, 1, "trace-worker")
        assert claim is not None and dispatch.traceparent == claim.traceparent
        assert claim.request_id == dispatch.request_id == "request-trace-test"
        assert (
            get_current_span(trace_context(claim.traceparent)).get_span_context().trace_id
            == origin_context.trace_id
        )
        assert (
            get_current_span(trace_context(claim.traceparent)).get_span_context().span_id
            == origin_context.span_id
        )
    finally:
        provider.shutdown()


def test_idempotency_quota_cancel_and_owned_event_replay(runtime):
    _, factory, client, headers, other, other_headers, owner = runtime
    assert other.get(RUNS).json()["data"]["items"] == []
    assert client.post(RUNS, json=CHECK).status_code == 403
    assert (
        client.post(
            RUNS, json=CHECK, headers={**headers, "Origin": "https://other.example"}
        ).status_code
        == 403
    )
    key = {**headers, "Idempotency-Key": "same-workflow"}
    with ThreadPoolExecutor(max_workers=4) as pool:
        retries = list(pool.map(lambda _: client.post(RUNS, json=CHECK, headers=key), range(4)))
    assert all(response.status_code == 202 for response in retries)
    run_id = retries[0].json()["data"]["run_id"]
    assert {response.json()["data"]["run_id"] for response in retries} == {run_id}
    assert retries[0].headers["Location"] == f"{RUNS}/{run_id}"
    assert client.post(RUNS, json=CHECK, headers=headers).status_code == 429
    with factory() as db:
        assert (
            len(
                db.scalars(
                    select(EnqueueOutbox).where(EnqueueOutbox.aggregate_id == UUID(run_id))
                ).all()
            )
            == 1
        )
        row = db.scalar(select(QuotaReservation).where(QuotaReservation.user_id == owner))
        assert row and row.status == "reserved"

    path = f"{RUNS}/{run_id}"
    assert other.get(path).status_code == 404
    assert other.get(path + "/events").status_code == 404
    assert other.post(path + "/cancel", headers=other_headers).status_code == 404
    assert client.post(path + "/cancel", headers=headers).json()["data"]["status"] == "cancelled"
    assert client.post(path + "/cancel", headers=headers).json()["data"]["last_event_id"] == 2
    assert client.post(RUNS, json=CHECK, headers=key).json()["data"]["run_id"] == run_id
    events = client.get(path + "/events")
    assert events.headers["Cache-Control"] == "no-store"
    assert events.headers["X-Accel-Buffering"] == "no"
    assert [event["type"] for event in payloads(events)] == ["run_queued", "run_cancelled"]
    assert [
        e["seq"]
        for e in payloads(client.get(path + "/events?after=0", headers={"Last-Event-ID": "1"}))
    ] == [2]
    assert payloads(client.get(path + "/events?after=2")) == []
    assert client.get(path + "/events?after=3").status_code == 409
    assert client.get(path + "/events", headers={"Last-Event-ID": "-1"}).status_code == 422
    with factory() as db:
        row = db.scalar(select(QuotaReservation).where(QuotaReservation.user_id == owner))
        assert row and row.status == "released" and row.settled_amount == 0
    assert client.post(RUNS, json=CHECK, headers=headers).status_code == 202


def test_redis_dispatch_worker_recovery_and_checkpoint_replay(runtime):
    settings, factory, client, headers, _, _, _ = runtime
    if settings.redis_url is None:
        pytest.skip("Set CAREERAGENT_TEST_REDIS_URL to a dedicated Redis test database")
    run_id = client.post(RUNS, json=CHECK, headers=headers).json()["data"]["run_id"]

    async def scenario():
        await checkpoints.initialize(settings)
        ctx = {"settings": settings, "factory": factory, "worker_id": "interrupted-worker"}
        delivery = asyncio.create_task(run_delivery(ctx, run_id, 1))
        try:
            async with asyncio.timeout(8):
                while True:
                    with factory() as db:
                        verify = db.get(ResearchTask, (UUID(run_id), "verify"))
                        if verify and verify.status == "running":
                            break
                    if delivery.done():
                        delivery.result()
                        raise AssertionError(state(client, run_id))
                    await asyncio.sleep(0.03)
        finally:
            delivery.cancel()
            await asyncio.gather(delivery, return_exceptions=True)

        # A stopped worker can no longer renew the lease. Keep the same Run and checkpoint thread.
        with factory.begin() as db:
            run = db.get(ResearchRun, UUID(run_id))
            run.lease_expires_at = datetime.now(UTC) - timedelta(seconds=1)
        with factory() as db:
            research.recover(db, settings)
        assert state(client, run_id)["status"] == "queued"

        redis = await create_pool(
            redis_settings(settings), job_serializer=encode_job, job_deserializer=json.loads
        )
        try:
            await dispatch_once(factory, redis)
            await redis.enqueue_job("run_delivery", run_id, 1, _queue_name=RESEARCH_QUEUE)
            await redis.enqueue_job("run_delivery", run_id, 2, _queue_name=RESEARCH_QUEUE)
            worker = build_worker(settings, factory, burst=True)
            try:
                await worker.run_check()
            finally:
                await worker.close()
        finally:
            await redis.aclose()

        assert state(client, run_id)["status"] == "succeeded", state(client, run_id)
        async with checkpoints.connection(settings) as conn:
            saver = checkpoints.saver(conn)
            saved = await saver.aget_tuple({"configurable": {"thread_id": run_id}})
            assert saved and saved.checkpoint["channel_values"]["stage"] == 2
            await saver.adelete_thread(run_id)

    run_async(scenario())
    assert state(client, run_id)["status"] == "succeeded"
    events = payloads(client.get(f"{RUNS}/{run_id}/events"))
    assert [item["seq"] for item in events] == list(range(1, len(events) + 1))
    assert [item["type"] for item in events].count("run_succeeded") == 1
    assert [item["type"] for item in events].count("run_resumed") == 1
    assert [item["task_id"] for item in events if item["type"] == "task_completed"] == [
        "prepare",
        "verify",
    ]
    with factory() as db:
        tasks = {
            row.task_id: row.attempt_count
            for row in db.scalars(select(ResearchTask).where(ResearchTask.run_id == UUID(run_id)))
        }
        assert tasks == {"prepare": 1, "verify": 2}
        quota = db.scalar(select(QuotaReservation).where(QuotaReservation.run_id == UUID(run_id)))
        assert quota and quota.status == "settled" and quota.settled_amount == 1


def test_outbox_retries_unavailable_transport_and_recovers_lost_redis_message(runtime):
    settings, factory, client, headers, _, _, _ = runtime
    if settings.redis_url is None:
        pytest.skip("Set CAREERAGENT_TEST_REDIS_URL to a dedicated Redis test database")
    run_id = client.post(RUNS, json=CHECK, headers=headers).json()["data"]["run_id"]
    key = f"research:{run_id}:1"

    class UnavailableQueue:
        async def enqueue_job(self, *_args, **_kwargs):
            raise RedisConnectionError()

    def make_due(expected: str, attempts: int) -> None:
        with factory.begin() as db:
            item = db.get(EnqueueOutbox, key)
            assert item.status == expected and item.attempt_count == attempts
            item.available_at = datetime.now(UTC)

    async def scenario():
        await checkpoints.initialize(settings)
        await dispatch_once(factory, UnavailableQueue())
        make_due("pending", 1)
        redis = await create_pool(
            redis_settings(settings), job_serializer=encode_job, job_deserializer=json.loads
        )
        try:
            await dispatch_once(factory, redis)
            assert await redis.zscore(RESEARCH_QUEUE, key) is not None
            await redis.delete(f"arq:job:{key}")
            await redis.zrem(RESEARCH_QUEUE, key)
            make_due("delivered", 2)
            await dispatch_once(factory, redis)
            assert await redis.zscore(RESEARCH_QUEUE, key) is not None
            worker = build_worker(settings, factory, burst=True)
            try:
                await worker.run_check()
            finally:
                await worker.close()
        finally:
            await redis.aclose()
        async with checkpoints.connection(settings) as conn:
            await checkpoints.saver(conn).adelete_thread(run_id)

    run_async(scenario())
    assert state(client, run_id)["status"] == "succeeded"
    make_due("delivered", 3)


@pytest.mark.parametrize("terminal", ["cancelled", "timeout", "recovery_exhausted"])
def test_running_cancel_timeout_and_safe_failure(runtime, terminal):
    settings, factory, client, headers, _, _, _ = runtime
    settings = settings.model_copy(update={"research_max_attempts": 1})
    run_id = client.post(RUNS, json=CHECK, headers=headers).json()["data"]["run_id"]
    identifier = UUID(run_id)
    with factory() as db:
        claim = research.claim_run(db, settings, identifier, 1, "test-worker")
    assert claim is not None

    if terminal == "cancelled":
        result = client.post(f"{RUNS}/{run_id}/cancel", headers=headers).json()["data"]
        assert result["status"] == "running"
        with factory() as db:
            research.finish_claim(db, claim, "succeeded")
    else:
        with factory.begin() as db:
            run = db.get(ResearchRun, identifier)
            now = datetime.now(UTC)
            if terminal == "timeout":
                run.deadline_at = now
            else:
                run.lease_expires_at = now
        with factory() as db:
            research.recover(db, settings)
    result = state(client, run_id)
    expected = {
        "cancelled": None,
        "timeout": "RUN_TIMEOUT",
        "recovery_exhausted": "WORKER_RECOVERY_EXHAUSTED",
    }
    assert result["status"] == ("cancelled" if terminal == "cancelled" else "failed")
    assert result["error_code"] == expected[terminal]
    with factory() as db:
        assert research.claim_run(db, settings, identifier, 1, "duplicate") is None
    assert (
        client.post(f"{RUNS}/{run_id}/cancel", headers=headers).json()["data"]["last_event_id"]
        == result["last_event_id"]
    )


def test_model_budget_retry_reconciliation_and_no_ambiguous_replay(runtime):
    base, factory, client, headers, _, _, _ = runtime
    configured = base.model_dump(exclude={"llm_api_base_url"})
    settings = Settings(
        _env_file=None,
        **{
            **configured,
            "llm_model_id": "fixture-model",
            "llm_input_usd_per_million": "1",
            "llm_output_usd_per_million": "2",
            "llm_timeout_seconds": 0.1,
            "research_max_model_tokens": 4500,
        },
        llm_api_base_url="http://127.0.0.1:9999/v1",
    )
    run_id = UUID(client.post(RUNS, json=CHECK, headers=headers).json()["data"]["run_id"])
    with factory() as db:
        claim = research.claim_run(db, settings, run_id, 1, "model-worker")
    assert claim is not None

    class Output(BaseModel):
        count: int

    requests = []

    async def provider(request: httpx.Request) -> httpx.Response:
        requests.append(json.loads(request.content))
        assert request.url.path == "/v1/chat/completions"
        if len(requests) == 3:
            await asyncio.sleep(0.25)
        return httpx.Response(
            200,
            headers={"x-request-id": f"fixture-{len(requests)}"},
            json={
                "usage": {"prompt_tokens": 20, "completion_tokens": 6},
                "choices": [
                    {
                        "message": {
                            "content": '{"count":"invalid"}'
                            if len(requests) == 1
                            else '{"count":2}'
                        }
                    }
                ],
            },
        )

    async def call():
        async with httpx.AsyncClient(transport=httpx.MockTransport(provider)) as http:
            gateway = ModelGateway(settings, factory, http)
            result = await gateway.structured_output(
                claim,
                "plan",
                "first",
                system="return JSON",
                context="private fixture",
                output=Output,
            )
            assert result.count == 2
            with pytest.raises(ModelFailure, match="MODEL_CALL_ALREADY_RECORDED"):
                await gateway.structured_output(
                    claim,
                    "plan",
                    "first",
                    system="return JSON",
                    context="private fixture",
                    output=Output,
                )
            with pytest.raises(ModelFailure, match="MODEL_BUDGET_EXCEEDED"):
                await gateway.structured_output(
                    claim, "plan", "large", system="return JSON", context="x" * 4500, output=Output
                )
            with pytest.raises(ModelFailure, match="MODEL_TIMEOUT"):
                await gateway.structured_output(
                    claim,
                    "plan",
                    "timeout",
                    system="return JSON",
                    context="private fixture",
                    output=Output,
                )
            with pytest.raises(ModelFailure, match="MODEL_CALL_ALREADY_RECORDED"):
                await gateway.structured_output(
                    claim,
                    "plan",
                    "timeout",
                    system="return JSON",
                    context="private fixture",
                    output=Output,
                )

    run_async(call())
    assert len(requests) == 3
    with factory() as db:
        usage = list(
            db.scalars(
                select(ModelUsage)
                .where(ModelUsage.run_id == run_id)
                .order_by(ModelUsage.recorded_at)
            )
        )
        assert [row.status for row in usage] == ["invalid_output", "completed", "unknown"]
        assert usage[0].prompt_tokens == 20 and usage[1].completion_tokens == 6
        assert usage[2].prompt_tokens is None and usage[2].reserved_cost > 0
