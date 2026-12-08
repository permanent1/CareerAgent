import hmac
from datetime import UTC, datetime, timedelta
from secrets import token_urlsafe
from uuid import UUID

from redis import Redis
from redis.exceptions import RedisError
from sqlalchemy import delete, select, text, update
from sqlalchemy.orm import Session, sessionmaker

from app.api.admin_contracts import AccountExport, DeletionReceipt, DeletionStatus
from app.core.config import Settings
from app.db import job_actions as actions
from app.db import jobs, learning, research, resumes
from app.db.accounts import ActionToken, AuthRateLimit, ConsentRecord, Profile, User
from app.db.admin import DeletionRequest, ProductEvent, UserFeedback
from app.domain.accounts import DEV_ADMIN_EMAIL, AccountError
from app.integrations.resume_files import ResumeFiles
from app.repositories.accounts import revoke_sessions
from app.services.accounts import digest, passwords

OWNED = (
    Profile,
    ConsentRecord,
    jobs.JobImport,
    jobs.SavedJobSearch,
    resumes.Resume,
    resumes.ProfileSkill,
    resumes.JobMatchResult,
    research.ResearchRun,
    research.ResearchReport,
    learning.SkillFeedback,
    learning.LearningProgress,
    learning.LearningPlan,
    learning.PracticeAttempt,
    learning.TutorSession,
    actions.SavedJob,
    actions.Application,
    actions.JobSubscription,
    actions.JobNotification,
    UserFeedback,
)
EXPORT_OMIT = {
    "password_hash",
    "file_object_key",
    "file_sha256",
    "object_key",
    "import_hash",
    "lease_token",
    "locked_by",
    "traceparent",
    "idempotency_key",
    "handled_by",
}


def export(db: Session, owner: UUID) -> AccountExport:
    db.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ"))
    records = {}

    def read(model, access, *public_columns):
        table = model.__table__
        columns = public_columns or tuple(
            column for column in table.c if column.name not in EXPORT_OMIT
        )
        records[table.name] = [
            dict(row) for row in db.execute(select(*columns).where(access)).mappings()
        ]

    users = User.__table__.c
    read(
        User,
        User.id == owner,
        users.id,
        users.email,
        users.username,
        users.role,
        users.created_at,
        users.email_verified_at,
        users.last_login_at,
    )
    for model in OWNED:
        read(model, model.user_id == owner)
    children = (
        (jobs.JobSnapshot, jobs.JobSnapshot.job_id, jobs.Job, jobs.Job.owner_user_id),
        (jobs.JobEvidence, jobs.JobEvidence.job_id, jobs.Job, jobs.Job.owner_user_id),
        (jobs.JobChangeEvent, jobs.JobChangeEvent.job_id, jobs.Job, jobs.Job.owner_user_id),
        (
            research.RunEvent,
            research.RunEvent.run_id,
            research.ResearchRun,
            research.ResearchRun.user_id,
        ),
        (
            research.ResearchTask,
            research.ResearchTask.run_id,
            research.ResearchRun,
            research.ResearchRun.user_id,
        ),
        (
            research.ReportClaim,
            research.ReportClaim.report_id,
            research.ResearchReport,
            research.ResearchReport.user_id,
        ),
        (
            actions.ApplicationEvent,
            actions.ApplicationEvent.application_id,
            actions.Application,
            actions.Application.user_id,
        ),
        (
            learning.LearningPlanJob,
            learning.LearningPlanJob.plan_id,
            learning.LearningPlan,
            learning.LearningPlan.user_id,
        ),
        (
            learning.LearningPlanItem,
            learning.LearningPlanItem.plan_id,
            learning.LearningPlan,
            learning.LearningPlan.user_id,
        ),
        (
            learning.TutorMessage,
            learning.TutorMessage.session_id,
            learning.TutorSession,
            learning.TutorSession.user_id,
        ),
    )
    read(jobs.Job, jobs.Job.owner_user_id == owner)
    for child, link, parent, ownership in children:
        read(child, link.in_(select(parent.id).where(ownership == owner)))
    return AccountExport(exported_at=datetime.now(UTC), records=records)


def require_active_owner(db: Session, owner: UUID) -> None:
    if not db.scalar(
        select(User.id).where(User.id == owner, User.status == "active").with_for_update(read=True)
    ):
        raise AccountError(401, "UNAUTHENTICATED", "会话已失效，请重新登录。")


def request_delete(db: Session, settings: Settings, owner: UUID, password: str) -> DeletionReceipt:
    user = db.get(User, owner, with_for_update=True)
    if not user or user.status != "active":
        raise AccountError(409, "ACCOUNT_DELETION_PENDING", "账户已停用或正在清理。")
    if (user.email or "").lower() == DEV_ADMIN_EMAIL:
        valid = (
            settings.dev_admin_login
            and settings.dev_admin_password
            and hmac.compare_digest(
                settings.dev_admin_password.get_secret_value().encode(), password.encode()
            )
        )
    else:
        valid = passwords.verify(password, user.password_hash)
    if not valid:
        raise AccountError(403, "INVALID_CREDENTIALS", "密码验证失败。")
    now = datetime.now(UTC)
    user.status = "deletion_pending"
    revoke_sessions(db, owner, now)
    db.execute(delete(ActionToken).where(ActionToken.user_id == owner))
    db.execute(
        update(research.ResearchRun)
        .where(
            research.ResearchRun.user_id == owner,
            research.ResearchRun.status.in_(
                ("queued", "running", "awaiting_input", "recovery_pending")
            ),
        )
        .values(cancel_requested_at=now)
    )
    token = token_urlsafe(32)
    item = DeletionRequest(
        user_id=owner,
        token_hash=digest(token),
        created_at=now,
        next_attempt_at=now,
        expires_at=now + timedelta(days=30),
    )
    db.add(item)
    db.flush()
    return DeletionReceipt(**DeletionStatus.model_validate(item).model_dump(), status_token=token)


def deletion_status(db: Session, identifier: UUID, token: str) -> DeletionStatus:
    row = db.get(DeletionRequest, identifier)
    if (
        not row
        or row.expires_at <= datetime.now(UTC)
        or not hmac.compare_digest(row.token_hash, digest(token))
    ):
        raise AccountError(404, "DELETION_RECEIPT_NOT_FOUND", "凭证无效或已过期。")
    return DeletionStatus.model_validate(row)


class CleanupRetry(Exception):
    def __init__(self, code: str) -> None:
        self.code = code


def _remove_queue(settings: Settings, deliveries: list[tuple[str, str]]) -> None:
    if not deliveries:
        return
    if settings.redis_url is None:
        raise CleanupRetry("QUEUE_UNAVAILABLE")
    try:
        with (
            Redis.from_url(
                settings.redis_url.get_secret_value(), socket_connect_timeout=3, socket_timeout=3
            ) as redis,
            redis.pipeline(transaction=True) as commands,
        ):
            for key, queue in deliveries:
                commands.zrem(queue, key)
                commands.delete(f"arq:job:{key}", f"arq:result:{key}", f"arq:retry:{key}")
            commands.execute()
    except (RedisError, OSError) as exc:
        raise CleanupRetry("QUEUE_UNAVAILABLE") from exc


def _purge(db: Session, settings: Settings, owner: UUID) -> None:
    db.execute(select(User.id).where(User.id == owner).with_for_update())
    runs = list(
        db.scalars(select(research.ResearchRun.id).where(research.ResearchRun.user_id == owner))
    )
    for identifier in runs:
        if not db.scalar(
            text("SELECT pg_try_advisory_xact_lock(hashtextextended(:run, 501))"),
            {"run": str(identifier)},
        ):
            raise CleanupRetry("RESEARCH_SETTLING")
    if runs:
        outbox = list(
            db.scalars(
                select(research.EnqueueOutbox)
                .where(research.EnqueueOutbox.aggregate_id.in_(runs))
                .with_for_update()
            )
        )
        if any(
            row.status == "processing" and row.available_at > datetime.now(UTC) for row in outbox
        ):
            raise CleanupRetry("RESEARCH_SETTLING")
        deliveries = [(row.event_key, row.queue_name) for row in outbox]
        _remove_queue(settings, deliveries)
        for name in ("checkpoints", "checkpoint_blobs", "checkpoint_writes"):
            table = f"careeragent_checkpoints.{name}"
            if db.scalar(text("SELECT to_regclass(:table) IS NOT NULL"), {"table": table}):
                db.execute(
                    text(f"DELETE FROM {table} WHERE thread_id = ANY(:runs)"),
                    {"runs": [str(run) for run in runs]},
                )
    doc_keys = set(
        db.scalars(select(resumes.Resume.file_object_key).where(resumes.Resume.user_id == owner))
    )
    job_keys = set(
        db.scalars(
            select(jobs.JobSnapshot.object_key)
            .join(jobs.Job, jobs.Job.id == jobs.JobSnapshot.job_id)
            .where(jobs.Job.owner_user_id == owner)
        )
    )
    files = ResumeFiles(settings)
    try:
        for key in sorted(doc_keys | job_keys):
            files.delete(key)
    except AccountError as exc:
        raise CleanupRetry("FILE_STORAGE_UNAVAILABLE") from exc
    user = db.get(User, owner)
    identities = (str(owner), user.email or "", user.username or "") if user else (str(owner),)
    hashes = [digest("subject:" + value.lower()) for value in identities if value]
    db.execute(delete(AuthRateLimit).where(AuthRateLimit.subject_hash.in_(hashes)))
    db.execute(delete(User).where(User.id == owner))


def process_due(factory: sessionmaker[Session], settings: Settings) -> None:
    now = datetime.now(UTC)
    with factory.begin() as db:
        db.execute(
            delete(DeletionRequest).where(
                DeletionRequest.status == "completed", DeletionRequest.expires_at <= now
            )
        )
        db.execute(delete(ProductEvent).where(ProductEvent.day < now.date() - timedelta(days=90)))
        item = db.scalar(
            select(DeletionRequest)
            .where(
                DeletionRequest.status.in_(("pending", "retrying")),
                DeletionRequest.next_attempt_at <= now,
            )
            .order_by(DeletionRequest.next_attempt_at, DeletionRequest.id)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        if not item:
            return
        item.attempts += 1
        try:
            with db.begin_nested():
                if item.user_id:
                    _purge(db, settings, item.user_id)
        except CleanupRetry as exc:
            item.status = "retrying"
            item.error_code = exc.code
            item.next_attempt_at = now + timedelta(
                seconds=min(1800, 5 * 2 ** min(item.attempts, 9))
            )
        else:
            item.status = "completed"
            item.user_id = None
            item.error_code = None
            item.completed_at = datetime.now(UTC)
