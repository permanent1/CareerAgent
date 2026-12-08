import re
from datetime import UTC, datetime
from hashlib import sha256
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.resume_contracts import (
    PersonalSkill,
    ResumeConfirm,
    ResumeDetail,
    ResumeSummary,
    SkillSubmission,
)
from app.core.config import Settings
from app.db.accounts import Profile
from app.db.research import ResearchRun, ResearchTask
from app.db.resumes import ProfileSkill, Resume
from app.domain.accounts import AccountError
from app.domain.research import TERMINAL_STATES
from app.domain.resume import canonical_skill, parse_resume
from app.domain.resume_profile import parse_profile
from app.integrations.resume_files import ResumeFiles
from app.integrations.resume_pdf import extract_pdf
from app.repositories import accounts
from app.repositories import resumes as repo
from app.services.account_data import require_active_owner
from app.services.accounts import require_rate_limit


def _require_profile(db: Session, owner: UUID) -> Profile:
    profile = accounts.get_profile(db, owner, lock=True)
    if profile is None:
        raise AccountError(404, "PROFILE_NOT_FOUND", "找不到个人档案。")
    return profile


def _require_resume(db: Session, owner: UUID, resume_id: UUID, *, lock: bool = False) -> Resume:
    resume = repo.owned_resume(db, owner, resume_id, lock=lock)
    if resume is None:
        raise AccountError(404, "RESUME_NOT_FOUND", "找不到简历。")
    return resume


def _detail(resume: Resume) -> ResumeDetail:
    return ResumeDetail(
        **ResumeSummary.model_validate(resume).model_dump(),
        preview=resume.parsed_content,
        parse_run_id=resume.parse_run_id,
    )


def list_resumes(db: Session, owner: UUID) -> list[ResumeSummary]:
    rows = db.scalars(repo.owned_resumes(owner).order_by(Resume.created_at.desc(), Resume.id))
    return [ResumeSummary.model_validate(row) for row in rows]


def resume_detail(db: Session, owner: UUID, resume_id: UUID) -> ResumeDetail:
    resume = _require_resume(db, owner, resume_id)
    if resume.parse_status == "deleting":
        raise AccountError(404, "RESUME_NOT_FOUND", "简历正在删除。")
    result = _detail(resume)
    if resume.parse_run_id:
        task = db.get(ResearchTask, (resume.parse_run_id, "resume_extract"))
        if task and task.result_summary:
            result.discarded_fields = task.result_summary.get("discarded_fields", [])
    return result


def create_resume(
    db: Session, settings: Settings, owner: UUID, data: bytes, mime: str, file_name: str
) -> ResumeDetail:
    checksum = sha256(data).hexdigest()
    require_rate_limit(db, "parse_resume", str(owner), 30)
    parsed_text = extract_pdf(data) if mime == "application/pdf" else data.decode("utf-8")
    preview = parse_profile(parsed_text, parse_resume(parsed_text))
    with db.begin():
        require_active_owner(db, owner)
        _require_profile(db, owner)
        old = db.scalar(repo.owned_resumes(owner).where(Resume.file_sha256 == checksum))
        if old is not None:
            if old.parse_status == "deleting":
                raise AccountError(409, "RESUME_DELETE_PENDING", "该简历正在删除，请先完成删除。")
            if old.parse_status == "draft":
                prior = db.get(ResearchRun, old.parse_run_id) if old.parse_run_id else None
                if prior is None or (
                    prior.status in TERMINAL_STATES and prior.status != "succeeded"
                ):
                    old.parsed_content = preview.model_dump(mode="json")
            return _detail(old)
        count = db.scalar(select(func.count()).select_from(repo.owned_resumes(owner).subquery()))
        if count is not None and count >= 30:
            raise AccountError(409, "RESUME_LIMIT", "已达到每个账户 30 份简历的上限。")
        name = re.sub(r"[\x00-\x1f\x7f/\\]", "", file_name).strip()[:160] or "简历.pdf"
        link = f"resumes/{owner}/{checksum}"
        try:
            ResumeFiles(settings).put(link, data, mime)
        except AccountError as exc:
            raise AccountError(
                503, "RESUME_STORAGE_UNAVAILABLE", "无法保存简历文件，请稍后重试。"
            ) from exc
        row = Resume(
            user_id=owner,
            file_object_key=link,
            file_sha256=checksum,
            file_name=name,
            mime_type=mime,
            file_size_bytes=len(data),
            parsed_content=preview.model_dump(mode="json"),
        )
        db.add(row)
        db.flush()
        return _detail(row)


def confirm_resume(db: Session, owner: UUID, resume_id: UUID, body: ResumeConfirm) -> ResumeDetail:
    with db.begin():
        profile = _require_profile(db, owner)
        resume = _require_resume(db, owner, resume_id, lock=True)
        if resume.parse_status != "draft":
            raise AccountError(409, "RESUME_NOT_DRAFT", "只有待确认的简历可以应用到档案。")
        if resume.parse_run_id:
            from app.domain.research import TERMINAL_STATES
            from app.services.research import require_owned

            if require_owned(db, owner, resume.parse_run_id).status not in TERMINAL_STATES:
                raise AccountError(409, "RESUME_PARSING", "请等待 AI 解析完成，或先取消解析任务。")
        if profile.profile_version != body.profile_version:
            raise AccountError(409, "PROFILE_VERSION_CONFLICT", "档案已更新，请重新读取后再确认。")
        values = body.preview.model_dump(mode="json", exclude={"skills"}, exclude_none=True)
        provenance = dict(profile.resume_field_sources)
        for field, value in values.items():
            if value != [] and getattr(profile, field) != value:
                setattr(profile, field, value)
                provenance[field] = str(resume.id)
            elif value != [] and field in provenance:
                provenance[field] = str(resume.id)
        profile.resume_field_sources = provenance
        detected = {canonical_skill(skill)[0] for skill in resume.parsed_content.get("skills", [])}
        existing_self = set(
            db.scalars(
                repo.skills_for_user(owner)
                .with_only_columns(ProfileSkill.skill_key)
                .where(ProfileSkill.evidence_type == "self_reported")
            )
        )
        for key, name in dict(canonical_skill(skill) for skill in body.preview.skills).items():
            supported = key in detected
            if not supported:
                if key in existing_self:
                    continue
                if len(existing_self) >= 100:
                    raise AccountError(409, "SKILL_LIMIT", "已达到 100 条自评技能上限。")
                existing_self.add(key)
            db.add(
                ProfileSkill(
                    user_id=owner,
                    source_resume_id=resume.id if supported else None,
                    skill_key=key,
                    skill_name=name,
                    evidence_type="resume_supported" if supported else "self_reported",
                )
            )
        profile.profile_version += 1
        resume.parsed_content = body.preview.model_dump(mode="json")
        resume.parse_status = "confirmed"
        resume.confirmed_at = datetime.now(UTC)
        db.flush()
        return _detail(resume)


def download_resume(
    db: Session, settings: Settings, owner: UUID, resume_id: UUID
) -> tuple[str, bytes]:
    with db.begin():
        resume = _require_resume(db, owner, resume_id, lock=True)
        if resume.parse_status == "deleting":
            raise AccountError(404, "RESUME_NOT_FOUND", "简历正在删除。")
        try:
            return resume.mime_type, ResumeFiles(settings).get(resume.file_object_key)
        except AccountError as exc:
            raise AccountError(
                503, "RESUME_STORAGE_UNAVAILABLE", "无法读取简历文件，请稍后重试。"
            ) from exc


def delete_resume(db: Session, settings: Settings, owner: UUID, resume_id: UUID) -> None:
    with db.begin():
        profile = _require_profile(db, owner)
        resume = repo.owned_resume(db, owner, resume_id, lock=True)
        if resume is None:
            raise AccountError(404, "RESUME_NOT_FOUND", "找不到简历。")
        if resume.parse_status != "deleting":
            if resume.parse_run_id:
                from app.services.research import _event, require_owned

                run = require_owned(db, owner, resume.parse_run_id, lock=True)
                run.cancel_requested_at = datetime.now(UTC)
                _event(db, run, "run_cancel_requested", "简历已删除，解析任务已请求取消。")
            if resume.parse_status == "confirmed":
                provenance = dict(profile.resume_field_sources)
                for field, source in profile.resume_field_sources.items():
                    if source == str(resume_id):
                        setattr(profile, field, [] if field == "experiences" else None)
                        del provenance[field]
                profile.resume_field_sources = provenance
                skills = db.scalars(
                    repo.skills_for_user(owner).where(ProfileSkill.source_resume_id == resume_id)
                )
                for skill in skills:
                    db.delete(skill)
                profile.profile_version += 1
                repo.forget_match_history(db, owner)
            resume.parsed_content = {}
            resume.parse_status = "deleting"
    # Hold the row through object deletion so a concurrent retry cannot remove a re-upload.
    with db.begin():
        current = repo.owned_resume(db, owner, resume_id, lock=True)
        if current is None:
            return
        try:
            ResumeFiles(settings).delete(current.file_object_key)
        except AccountError as exc:
            raise AccountError(503, "RESUME_DELETE_RETRY", "简历文件删除未完成，请重试。") from exc
        db.delete(current)


def list_skills(db: Session, owner: UUID) -> list[PersonalSkill]:
    rows = db.scalars(
        repo.skills_for_user(owner).order_by(ProfileSkill.skill_name, ProfileSkill.id)
    )
    return [PersonalSkill.model_validate(item) for item in rows]


def add_skill(db: Session, owner: UUID, body: SkillSubmission) -> PersonalSkill:
    key, label = canonical_skill(body.name)
    if not key:
        raise AccountError(422, "INVALID_SKILL", "请输入技能名称。")
    with db.begin():
        profile = _require_profile(db, owner)
        row = db.scalar(
            repo.skills_for_user(owner).where(
                ProfileSkill.skill_key == key, ProfileSkill.evidence_type == "self_reported"
            )
        )
        if row is None:
            statement = repo.skills_for_user(owner).where(
                ProfileSkill.evidence_type == "self_reported"
            )
            if (db.scalar(select(func.count()).select_from(statement.subquery())) or 0) >= 100:
                raise AccountError(409, "SKILL_LIMIT", "已达到 100 条自评技能上限。")
            row = ProfileSkill(
                user_id=owner, skill_key=key, skill_name=label, evidence_type="self_reported"
            )
            db.add(row)
            profile.profile_version += 1
            db.flush()
        return PersonalSkill.model_validate(row)


def remove_skill(db: Session, owner: UUID, skill_id: UUID) -> None:
    with db.begin():
        profile = _require_profile(db, owner)
        row = db.scalar(repo.skills_for_user(owner).where(ProfileSkill.id == skill_id))
        if row is None:
            raise AccountError(404, "SKILL_NOT_FOUND", "找不到该技能记录。")
        db.delete(row)
        profile.profile_version += 1
