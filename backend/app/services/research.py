from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Literal, cast
from uuid import UUID, uuid4

from sqlalchemy import case, func, select, update
from sqlalchemy.orm import Session

from app.api.research_contracts import (
    ReportBody,
    ResearchEvent,
    ResearchRequest,
    ResearchRunAccepted,
    ResearchRunSummary,
)
from app.core.config import Settings
from app.db.accounts import User
from app.db.jobs import Job
from app.db.research import (
    EnqueueOutbox,
    ModelUsage,
    QuotaReservation,
    ResearchReport,
    ResearchRun,
    ResearchTask,
    RunEvent,
)
from app.domain.accounts import AccountError
from app.domain.research import (
    CHECK_GRAPH_VERSION,
    CHECK_WORKFLOW,
    RESEARCH_GRAPH_VERSION,
    RESEARCH_QUEUE,
    RESEARCH_WORKFLOW,
    RESUME_GRAPH_VERSION,
    RESUME_WORKFLOW,
    TERMINAL_STATES,
    ResearchFailure,
    ResearchStage,
    RunInterrupted,
    RunStatus,
    TerminalStatus,
)
from app.repositories import jobs as job_repo
from app.repositories import research as repo
from app.services.admin import count_event


@dataclass(frozen=True)
class Claim:
    run_id: UUID
    token: UUID
    request_id: str
    graph_version: str
    workflow: str
    deadline: datetime
    traceparent: str | None


@dataclass(frozen=True)
class Dispatch:
    run_id: UUID
    event_key: str
    generation: int
    queue: str
    token: UUID
    request_id: str
    traceparent: str | None


def _event(
    db: Session,
    run: ResearchRun,
    event_type: str,
    message: str,
    *,
    task_id: str | None = None,
    error_code: str | None = None,
    stage: ResearchStage | None = None,
    count: int | None = None,
) -> None:
    run.next_event_seq += 1
    payload = {"message": message, "status": run.status}
    if error_code:
        payload["error_code"] = error_code
    if stage:
        payload["stage"] = stage
    if count is not None:
        payload["count"] = count
    db.add(
        RunEvent(
            run_id=run.id,
            seq=run.next_event_seq,
            event_type=event_type,
            task_id=task_id,
            payload=payload,
            created_at=datetime.now(UTC),
        )
    )


def _queue(db: Session, run: ResearchRun, now: datetime) -> None:
    run.status = "queued"
    db.add(
        EnqueueOutbox(
            event_key=f"research:{run.id}:{run.generation}",
            aggregate_id=run.id,
            generation=run.generation,
            queue_name=RESEARCH_QUEUE,
            status="pending",
            available_at=now,
        )
    )
    _event(db, run, "run_queued", "任务已进入队列。", stage="queue")


def _clear_lease(run: ResearchRun) -> None:
    run.lease_token = None
    run.locked_by = None
    run.lease_expires_at = None


def _finish(
    db: Session, run: ResearchRun, status: TerminalStatus, now: datetime, code: str | None = None
) -> None:
    run.status = status
    run.finished_at = now
    run.error_code = code
    _clear_lease(run)
    db.execute(
        update(QuotaReservation)
        .where(QuotaReservation.run_id == run.id, QuotaReservation.status == "reserved")
        .values(
            status="settled" if run.started_at else "released",
            settled_amount=Decimal(1 if run.started_at else 0),
        )
    )
    db.execute(
        update(ModelUsage)
        .where(ModelUsage.run_id == run.id, ModelUsage.status == "pending")
        .values(status="unknown")
    )
    if status != "succeeded":
        task_status = "cancelled" if status == "cancelled" else "failed"
        for task in db.scalars(
            select(ResearchTask).where(
                ResearchTask.run_id == run.id, ResearchTask.status == "running"
            )
        ):
            task.status = task_status
            task.finished_at = now
            _event(
                db,
                run,
                f"task_{task_status}",
                "执行步骤已中止。",
                task_id=task.task_id,
                stage=cast(ResearchStage | None, task.stage),
            )
    message = {
        "succeeded": "AI 简历预览已保存。"
        if run.workflow == RESUME_WORKFLOW
        else "研究报告已保存。"
        if run.workflow == RESEARCH_WORKFLOW
        else "运行检查完成。",
        "failed": "任务未能完成。",
        "cancelled": "任务已取消。",
        "budget_exceeded": "任务已达到配置的预算。",
    }[status]
    _event(db, run, f"run_{status}", message, error_code=code)


def _accepted(run: ResearchRun) -> ResearchRunAccepted:
    path = f"/api/v1/research/runs/{run.id}"
    return ResearchRunAccepted(
        run_id=run.id,
        status=cast(RunStatus, run.status),
        status_url=path,
        events_url=f"{path}/events",
    )


def _summary(run: ResearchRun, report_id: UUID | None = None) -> ResearchRunSummary:
    return ResearchRunSummary(
        **_accepted(run).model_dump(),
        kind=cast(Literal["runtime_check", "research", "resume_parse"], run.workflow),
        question=run.research_input.get("question") if run.research_input else None,
        parent_run_id=run.parent_run_id,
        report_id=report_id,
        created_at=run.created_at,
        started_at=run.started_at,
        finished_at=run.finished_at,
        cancel_requested_at=run.cancel_requested_at,
        deadline_at=run.deadline_at,
        error_code=run.error_code,
        last_event_id=run.next_event_seq,
    )


def create(
    db: Session,
    settings: Settings,
    owner: UUID,
    request_id: str,
    key: str | None,
    *,
    traceparent: str | None = None,
    parameters: ResearchRequest | None = None,
    parent_run_id: UUID | None = None,
    resume_id: UUID | None = None,
) -> ResearchRunAccepted:
    with db.begin():
        # Lock the owner before reading the window to serialize concurrent quota reservations.
        user = db.get(User, owner, with_for_update=True)
        if not user or user.status != "active":
            raise AccountError(401, "UNAUTHENTICATED", "请先登录。")
        if parent_run_id:
            parent = require_owned(db, owner, parent_run_id)
            if not parent.research_input or parent.status not in TERMINAL_STATES:
                raise AccountError(409, "RUN_NOT_RETRYABLE", "只有已结束的研究可以重新发起。")
            parameters = ResearchRequest.model_validate(parent.research_input)
        payload = parameters.model_dump(mode="json") if parameters else None
        workflow = (
            RESUME_WORKFLOW if resume_id else RESEARCH_WORKFLOW if parameters else CHECK_WORKFLOW
        )
        if resume_id:
            from app.services.resume_ai import authorize

            resume = authorize(db, settings, owner, resume_id)
            if resume.parse_run_id:
                prior = require_owned(db, owner, resume.parse_run_id)
                if prior.status not in TERMINAL_STATES:
                    return _accepted(prior)
            payload = {"resume_id": str(resume_id)}
        if key is not None:
            existing = db.scalar(
                select(ResearchRun).where(
                    ResearchRun.user_id == owner, ResearchRun.idempotency_key == key
                )
            )
            if existing:
                if (
                    existing.workflow != workflow
                    or existing.research_input != payload
                    or existing.parent_run_id != parent_run_id
                ):
                    raise AccountError(409, "IDEMPOTENCY_CONFLICT", "此幂等键已用于其他任务。")
                return _accepted(existing)
        if parameters:
            if len(parameters.job_ids) > settings.research_max_sample:
                raise AccountError(422, "RESEARCH_TOO_MANY_JOBS", "所选岗位超过研究样本上限。")
            visible = (
                set(
                    db.scalars(
                        job_repo.visible_jobs(owner, parameters.scope)
                        .with_only_columns(Job.id)
                        .where(Job.id.in_(parameters.job_ids))
                    )
                )
                if parameters.job_ids
                else set()
            )
            if visible != set(parameters.job_ids):
                raise AccountError(404, "JOB_NOT_FOUND", "有岗位不存在或当前账号无权查看。")
        elif not resume_id and not settings.research_runtime_check_enabled:
            raise AccountError(403, "RUNTIME_CHECK_DISABLED", "当前环境未开启运行检查。")
        now = datetime.now(UTC)
        reserved = db.scalar(
            select(
                func.coalesce(
                    func.sum(
                        case(
                            (
                                QuotaReservation.status == "reserved",
                                QuotaReservation.reserved_amount,
                            ),
                            else_=QuotaReservation.settled_amount,
                        )
                    ),
                    0,
                )
            ).where(
                QuotaReservation.user_id == owner,
                QuotaReservation.quota_day == now.date(),
                QuotaReservation.quota_type == "research_run",
            )
        )
        if reserved >= settings.research_daily_run_limit:
            raise AccountError(429, "RESEARCH_QUOTA_EXCEEDED", "今日研究任务额度已用完。")
        deadline = now + timedelta(seconds=settings.research_max_runtime_seconds)
        run = ResearchRun(
            id=uuid4(),
            user_id=owner,
            request_id=request_id,
            traceparent=traceparent,
            idempotency_key=key,
            workflow=workflow,
            research_input=payload,
            parent_run_id=parent_run_id,
            graph_version=RESUME_GRAPH_VERSION
            if resume_id
            else RESEARCH_GRAPH_VERSION
            if parameters
            else CHECK_GRAPH_VERSION,
            status="queued",
            deadline_at=deadline,
            created_at=now,
            generation=1,
            next_event_seq=0,
        )
        db.add(run)
        if parameters:
            count_event(db, "research_started")
        db.flush()
        if resume_id:
            resume.parse_run_id = run.id
        db.add(
            QuotaReservation(
                run_id=run.id,
                user_id=owner,
                quota_type="research_run",
                quota_day=now.date(),
                reserved_amount=Decimal(1),
                status="reserved",
                expires_at=deadline,
            )
        )
        _queue(db, run, now)
        return _accepted(run)


def require_owned(db: Session, owner: UUID, run_id: UUID, *, lock: bool = False) -> ResearchRun:
    run = repo.owned(db, owner, run_id, lock=lock)
    if not run:
        raise AccountError(404, "RUN_NOT_FOUND", "找不到该任务。")
    return run


def detail(db: Session, owner: UUID, run_id: UUID) -> ResearchRunSummary:
    run = require_owned(db, owner, run_id)
    report_id = (
        db.scalar(
            select(ResearchReport.id).where(
                ResearchReport.run_id == run_id, ResearchReport.user_id == owner
            )
        )
        if run.status == "succeeded"
        else None
    )
    return _summary(run, report_id)


def list_runs(db: Session, owner: UUID, limit: int) -> list[ResearchRunSummary]:
    return [
        _summary(run, report_id)
        for run, report_id in db.execute(
            select(ResearchRun, ResearchReport.id)
            .outerjoin(ResearchReport, ResearchReport.run_id == ResearchRun.id)
            .where(ResearchRun.user_id == owner, ResearchRun.workflow != RESUME_WORKFLOW)
            .order_by(ResearchRun.created_at.desc(), ResearchRun.id.desc())
            .limit(limit)
        )
    ]


def cancel(db: Session, owner: UUID, run_id: UUID) -> ResearchRunSummary:
    with db.begin():
        run = require_owned(db, owner, run_id, lock=True)
        if run.status in TERMINAL_STATES or run.cancel_requested_at:
            return _summary(run)
        now = datetime.now(UTC)
        run.cancel_requested_at = now
        if run.status == "running":
            _event(db, run, "run_cancel_requested", "已请求取消任务。")
        else:
            _finish(db, run, "cancelled", now)
        return _summary(run)


def events(db: Session, run: ResearchRun, after: int) -> list[ResearchEvent]:
    return [
        ResearchEvent(
            run_id=run.id,
            seq=row.seq,
            type=row.event_type,
            task_id=row.task_id,
            timestamp=row.created_at,
            **row.payload,
        )
        for row in repo.replay(db, run, after)
    ]


def recover(db: Session, settings: Settings) -> None:
    with db.begin():
        now = datetime.now(UTC)
        for run in repo.recoverable(db, now):
            if run.cancel_requested_at:
                _finish(db, run, "cancelled", now)
            elif run.deadline_at <= now:
                _finish(db, run, "failed", now, "RUN_TIMEOUT")
            elif run.generation >= settings.research_max_attempts:
                _finish(db, run, "failed", now, "WORKER_RECOVERY_EXHAUSTED")
            else:
                run.status = "recovery_pending"
                _clear_lease(run)
                _event(db, run, "run_recovery_pending", "执行租约已过期，正在安排恢复。")
                run.generation += 1
                _queue(db, run, now)


def claim_dispatches(db: Session) -> list[Dispatch]:
    with db.begin():
        now = datetime.now(UTC)
        claimed = []
        for row, request_id, traceparent in repo.dispatchable(db, now):
            token = uuid4()
            row.status = "processing"
            row.available_at = now + timedelta(seconds=10)
            row.attempt_count += 1
            row.dispatch_token = token
            claimed.append(
                Dispatch(
                    row.aggregate_id,
                    row.event_key,
                    row.generation,
                    row.queue_name,
                    token,
                    request_id,
                    traceparent,
                )
            )
        return claimed


def dispatch_result(db: Session, item: Dispatch, delivered: bool) -> None:
    with db.begin():
        row = db.get(EnqueueOutbox, item.event_key, with_for_update=True)
        if not row or row.dispatch_token != item.token:
            return
        now = datetime.now(UTC)
        row.status = "delivered" if delivered else "pending"
        row.last_error = None if delivered else "QUEUE_UNAVAILABLE"
        row.delivered_at = now if delivered else row.delivered_at
        row.dispatch_token = None
        # Redeliver an unclaimed generation even after Redis lost a previously acknowledged job.
        seconds = 15 if delivered else min(2 ** min(row.attempt_count, 4), 15)
        row.available_at = now + timedelta(seconds=seconds)


def current_delivery(db: Session, run_id: UUID, generation: int) -> bool:
    with db.begin():
        return (
            db.scalar(
                select(ResearchRun.id).where(
                    ResearchRun.id == run_id,
                    ResearchRun.generation == generation,
                    ResearchRun.status == "queued",
                    ResearchRun.cancel_requested_at.is_(None),
                )
            )
            is not None
        )


def claim_run(
    db: Session, settings: Settings, run_id: UUID, generation: int, worker: str
) -> Claim | None:
    with db.begin():
        run = repo.locked(db, run_id)
        if (
            not run
            or run.status != "queued"
            or run.generation != generation
            or run.cancel_requested_at
        ):
            return None
        now = datetime.now(UTC)
        if run.deadline_at <= now:
            _finish(db, run, "failed", now, "RUN_TIMEOUT")
            return None
        token = uuid4()
        resumed = run.started_at is not None
        run.status = "running"
        run.started_at = run.started_at or now
        run.lease_token = token
        run.locked_by = worker
        run.last_heartbeat_at = now
        run.lease_expires_at = now + timedelta(seconds=settings.research_lease_seconds)
        _event(
            db,
            run,
            "run_resumed" if resumed else "run_started",
            "后台 Worker 已开始执行。",
            stage="queue",
        )
        return Claim(
            run.id,
            token,
            run.request_id,
            run.graph_version,
            run.workflow,
            run.deadline_at,
            run.traceparent,
        )


def require_claim(db: Session, claim: Claim) -> ResearchRun:
    run = repo.locked(db, claim.run_id)
    if (
        not run
        or run.status != "running"
        or run.lease_token != claim.token
        or run.lease_expires_at is None
        or run.lease_expires_at <= datetime.now(UTC)
    ):
        raise RunInterrupted()
    return run


def heartbeat(db: Session, settings: Settings, claim: Claim) -> None:
    with db.begin():
        run = require_claim(db, claim)
        now = datetime.now(UTC)
        if run.cancel_requested_at or run.deadline_at <= now:
            raise RunInterrupted()
        run.last_heartbeat_at = now
        run.lease_expires_at = now + timedelta(seconds=settings.research_lease_seconds)


def finish_claim(
    db: Session,
    claim: Claim,
    status: TerminalStatus,
    code: str | None = None,
    *,
    report: ReportBody | None = None,
    model_id: str | None = None,
) -> tuple[TerminalStatus, str | None]:
    with db.begin():
        run = require_claim(db, claim)
        now = datetime.now(UTC)
        if run.cancel_requested_at:
            status, code = "cancelled", None
        elif run.deadline_at <= now:
            status, code = "failed", "RUN_TIMEOUT"
        if status == "succeeded" and run.workflow == RESEARCH_WORKFLOW:
            from app.services.research_materials import publish_report

            assert report is not None
            publish_report(db, run, report, model_id)
        _finish(db, run, status, now, code)
        return status, code


def step(db: Session, claim: Claim, task_id: str, *, complete: bool = False) -> bool:
    with db.begin():
        run = require_claim(db, claim)
        now = datetime.now(UTC)
        if run.cancel_requested_at or run.deadline_at <= now:
            raise RunInterrupted()
        task = db.get(ResearchTask, (run.id, task_id))
        if task is None:
            task = ResearchTask(run_id=run.id, task_id=task_id, status="running", attempt_count=0)
            db.add(task)
        if task.status == "completed":
            return False
        if complete:
            task.status = "completed"
            task.finished_at = now
            _event(db, run, "task_completed", "运行检查步骤已完成。", task_id=task_id)
        else:
            task.attempt_count += 1
            task.started_at = now
            _event(db, run, "task_started", "正在执行运行检查步骤。", task_id=task_id)
        return True


def current_run(db: Session, claim: Claim) -> ResearchRun:
    run = require_claim(db, claim)
    if run.cancel_requested_at or run.deadline_at <= datetime.now(UTC):
        raise RunInterrupted()
    return run


def execution_input(db: Session, claim: Claim) -> tuple[UUID, ResearchRequest]:
    with db.begin():
        run = current_run(db, claim)
        return run.user_id, ResearchRequest.model_validate(run.research_input)


def reserve_tool(db: Session, claim: Claim, maximum: int) -> None:
    with db.begin():
        run = current_run(db, claim)
        if run.tool_calls >= maximum:
            raise ResearchFailure("RESEARCH_TOOL_BUDGET_EXCEEDED")
        run.tool_calls += 1


def task_result(db: Session, claim: Claim, task_id: str) -> dict:
    with db.begin():
        current_run(db, claim)
        task = db.get(ResearchTask, (claim.run_id, task_id))
        if task is None or task.status != "completed" or task.result_summary is None:
            raise ResearchFailure("RESEARCH_TASK_RESULT_UNAVAILABLE")
        return task.result_summary


def workflow_task(
    db: Session,
    claim: Claim,
    task_id: str,
    stage: ResearchStage,
    *,
    result: dict | None = None,
    message: str,
    count: int | None = None,
) -> dict | None:
    with db.begin():
        run = current_run(db, claim)
        now = datetime.now(UTC)
        task = db.get(ResearchTask, (run.id, task_id))
        if task and task.status == "completed":
            return task.result_summary
        if task is None:
            task = ResearchTask(
                run_id=run.id, task_id=task_id, status="running", stage=stage, attempt_count=0
            )
            db.add(task)
        if result is None:
            task.attempt_count += 1
            task.started_at = now
            event = "task_started"
        else:
            task.status = "completed"
            task.result_summary = result
            task.finished_at = now
            event = "task_completed"
        _event(db, run, event, message, task_id=task_id, stage=stage, count=count)
        return result
