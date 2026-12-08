import re
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import and_, case, or_, select
from sqlalchemy.orm import Session

from app.api.resume_contracts import (
    ConditionCheck,
    EvidenceType,
    ExperienceEvidence,
    MatchResult,
    SkillCheck,
)
from app.db.accounts import Profile
from app.db.jobs import Job, JobEvidence, JobSnapshot
from app.db.learning import LearningProgress, Skill
from app.db.resumes import JobMatchResult, ProfileSkill
from app.domain.accounts import AccountError
from app.domain.jobs import SKILL_PATTERNS
from app.domain.learning import skill_signal
from app.domain.matching import DEGREE_LABELS, DEGREE_RANK, OPTIONAL, required_qualifications
from app.domain.resume import canonical_skill
from app.repositories import accounts, jobs, resumes

MODEL_VERSION = "rules-v3"
EVIDENCE_WEIGHT = {
    "self_reported": 1,
    "resume_supported": 2,
    "practice_completed": 3,
    "externally_verified": 4,
}
NEGATED_EXPERIENCE = re.compile(
    r"(?:未|没有|没)(?:实际|直接)?(?:使用|接触|掌握|用)过?\s*$"
    r"|\b(?:never|did not|didn't|have not|haven't)\s+(?:use[ds]?|work(?:ed)? with)\s*$",
    re.IGNORECASE,
)


def _job(db: Session, owner: UUID, job_id: UUID) -> Job:
    job = jobs.visible_job(db, job_id, owner)
    if job is None or job.current_snapshot_id is None:
        raise AccountError(404, "JOB_NOT_FOUND", "找不到该职位。")
    return job


@dataclass(frozen=True)
class SkillProof:
    skill_name: str
    evidence_type: EvidenceType


def skill_proofs(db: Session, profile: Profile) -> dict[str, SkillProof]:
    result: dict[str, SkillProof] = {}
    if not profile.skills_in_matching:
        return result
    rows = db.scalars(resumes.skills_for_user(profile.user_id).where(ProfileSkill.allow_matching))
    for row in rows:
        old = result.get(row.skill_key)
        if old is None or EVIDENCE_WEIGHT[row.evidence_type] > EVIDENCE_WEIGHT[old.evidence_type]:
            result[row.skill_key] = SkillProof(row.skill_name, row.evidence_type)
    study = db.execute(
        select(Skill.name, LearningProgress)
        .join(Skill, Skill.id == LearningProgress.skill_id)
        .where(LearningProgress.user_id == profile.user_id, LearningProgress.allow_matching)
    )
    for name, row in study:
        tag = skill_signal(row.allow_matching, row.passed_practice, row.self_assessment)
        key, normalized = canonical_skill(name)
        previous = result.get(key)
        if tag and (not previous or EVIDENCE_WEIGHT[tag] > EVIDENCE_WEIGHT[previous.evidence_type]):
            result[key] = SkillProof(normalized, tag)
    return result


def experience_skill_proofs(profile: Profile, patterns=None) -> dict[str, ExperienceEvidence]:
    evidence: dict[str, ExperienceEvidence] = {}
    if not profile.skills_in_matching:
        return evidence
    for experience in profile.experiences:
        for field in ("responsibility", "contribution"):
            description = experience.get(field) or ""
            if not description:
                continue
            for name, pattern in (patterns or SKILL_PATTERNS).items():
                if name in evidence:
                    continue
                match = next(
                    (
                        hit
                        for hit in pattern.finditer(description)
                        if not NEGATED_EXPERIENCE.search(
                            description[max(0, hit.start() - 40) : hit.start()]
                        )
                    ),
                    None,
                )
                if match:
                    start = max(match.start() - 45, 0)
                    end = min(match.end() + 65, len(description))
                    prefix = "…" if start else ""
                    suffix = "…" if end < len(description) else ""
                    evidence[name] = ExperienceEvidence(
                        organization=experience["organization"],
                        excerpt=f"{prefix}{description[start:end].strip()}{suffix}",
                    )
    return evidence


def _compare_conditions(profile: Profile, requirements: list[str]):
    facts = {
        "education_level": (
            DEGREE_RANK.get(profile.education_level),
            DEGREE_LABELS.get(profile.education_level),
        ),
        "graduation_year": (
            profile.graduation_year,
            f"{profile.graduation_year}届" if profile.graduation_year else None,
        ),
        "work_experience_months": (
            profile.work_experience_months,
            f"{profile.work_experience_months} 个月"
            if profile.work_experience_months is not None
            else None,
        ),
    }
    conditions: list[ConditionCheck] = []
    for requirement in required_qualifications(requirements):
        value, label = facts[requirement.field]
        if value is None:
            status = "unknown"
        else:
            fits = (
                value in requirement.target
                if isinstance(requirement.target, frozenset)
                else value >= requirement.target
            )
            status = "eligible" if fits else "ineligible"
        conditions.append(
            ConditionCheck(
                field=requirement.field,
                label=requirement.label,
                status=status,
                jd_excerpt=requirement.source,
                profile_evidence=label,
            )
        )
    overall = "unknown"
    if any(condition.status == "ineligible" for condition in conditions):
        overall = "ineligible"
    elif conditions and all(condition.status == "eligible" for condition in conditions):
        overall = "eligible"
    if not conditions:
        conditions.append(
            ConditionCheck(
                field="qualification",
                label="硬性资格",
                status="unknown",
                jd_excerpt=None,
                profile_evidence=None,
            )
        )
    return overall, conditions


def compare_snapshot(db: Session, profile: Profile, snapshot: JobSnapshot):
    eligibility, reasons = _compare_conditions(
        profile, snapshot.extracted_fields.get("requirements") or []
    )
    if not profile.skills_in_matching:
        return eligibility, reasons, [], []
    evidence = skill_proofs(db, profile)
    experience = experience_skill_proofs(profile)
    mentions = db.scalars(
        select(JobEvidence.source_excerpt).where(
            JobEvidence.snapshot_id == snapshot.id,
            JobEvidence.field_name == "skills",
        )
    ).all()
    checks = []
    for name in snapshot.extracted_fields.get("skills") or []:
        recorded = evidence.get(canonical_skill(name)[0])
        pattern = SKILL_PATTERNS.get(name)
        excerpt = next((text for text in mentions if pattern and pattern.search(text)), None)
        checks.append(
            SkillCheck(
                name=name,
                source=recorded.evidence_type if recorded else None,
                jd_excerpt=excerpt,
                experience_evidence=experience.get(name),
            )
        )
    gaps = [
        skill.name for skill in checks if skill.source is None and skill.experience_evidence is None
    ]
    return eligibility, reasons, checks, gaps


def analyze(db: Session, owner: UUID, job_id: UUID) -> MatchResult:
    with db.begin():
        profile = accounts.get_profile(db, owner, lock=True)
        if profile is None:
            raise AccountError(404, "PROFILE_NOT_FOUND", "找不到个人档案。")
        job = _job(db, owner, job_id)
        assert job.current_snapshot_id is not None
        snapshot = jobs.get_snapshot(db, job.id, job.current_snapshot_id)
        assert snapshot is not None
        previous = db.scalar(
            resumes.matches_for_user(owner, job.id).where(
                JobMatchResult.profile_version == profile.profile_version,
                JobMatchResult.snapshot_id == snapshot.id,
                JobMatchResult.model_version == MODEL_VERSION,
            )
        )
        if previous:
            return MatchResult.model_validate(previous)
        eligibility, reasons, skill_results, gaps = compare_snapshot(db, profile, snapshot)
        score = (
            round((len(skill_results) - len(gaps)) * 100 / len(skill_results), 2)
            if skill_results
            else None
        )
        row = JobMatchResult(
            user_id=owner,
            job_id=job.id,
            snapshot_id=snapshot.id,
            profile_version=profile.profile_version,
            eligibility=eligibility,
            match_score=score,
            reasons=[x.model_dump(mode="json") for x in reasons],
            skills=[x.model_dump(mode="json") for x in skill_results],
            skill_gaps=gaps,
            model_version=MODEL_VERSION,
            calculated_at=datetime.now(UTC),
        )
        db.add(row)
        db.flush()
        return MatchResult.model_validate(row)


def history(db: Session, owner: UUID, job_id: UUID) -> list[MatchResult]:
    _job(db, owner, job_id)
    matches = db.scalars(
        resumes.matches_for_user(owner, job_id)
        .order_by(JobMatchResult.calculated_at.desc())
        .limit(20)
    )
    return [MatchResult.model_validate(result) for result in matches]


def ranking(db: Session, owner: UUID):
    profile = accounts.get_profile(db, owner)
    if profile is None or not profile.personalized_matching:
        return ()
    evidence = skill_proofs(db, profile)
    pairs = [
        (Job.degree_requirement, DEGREE_RANK.get(profile.education_level), "degree_requirement"),
        (Job.graduation_year, profile.graduation_year, "graduation_year"),
        (Job.min_experience_months, profile.work_experience_months, "min_experience_months"),
    ]
    degree_rank = case(DEGREE_RANK, value=Job.degree_requirement, else_=None)
    conflicts = []
    for column, value, field in pairs:
        if value is None:
            continue
        explicit = (
            select(JobEvidence.id)
            .where(
                JobEvidence.snapshot_id == Job.current_snapshot_id,
                JobEvidence.field_name == field,
                ~JobEvidence.source_excerpt.op("~*")(OPTIONAL),
            )
            .correlate(Job)
            .exists()
        )
        incompatible = (
            degree_rank > value
            if field == "degree_requirement"
            else column > value
            if field == "min_experience_months"
            else column != value
        )
        # Stage 03 stores the first year only. Do not penalize multi-cohort requirements in ranking.
        if field == "graduation_year":
            explicit = (
                explicit
                & ~select(JobEvidence.id)
                .where(
                    JobEvidence.snapshot_id == Job.current_snapshot_id,
                    JobEvidence.field_name == "requirements",
                    JobEvidence.source_excerpt.op("~")("[0-9]{4}.*[-至到、/,].*[0-9]{4}"),
                )
                .correlate(Job)
                .exists()
            )
        conflicts.append(and_(explicit, incompatible))
    boosts = [
        case(
            (Job.skills.contains([entry.skill_name]), EVIDENCE_WEIGHT[entry.evidence_type]), else_=0
        )
        for entry in evidence.values()
    ]
    boosts.extend(
        case((Job.skills.contains([name]), 1), else_=0)
        for name in experience_skill_proofs(profile)
        if canonical_skill(name)[0] not in evidence
    )
    if profile.preferred_locations:
        matches = [
            jobs.literal_contains(Job.location_text, city) for city in profile.preferred_locations
        ]
        boosts.append(case((or_(*matches), 2), else_=0))
    if profile.target_categories:
        matches = [
            or_(
                jobs.literal_contains(Job.job_category, category),
                jobs.literal_contains(Job.title, category),
            )
            for category in profile.target_categories
        ]
        boosts.append(case((or_(*matches), 1), else_=0))
    ordered = [case((or_(*conflicts), 1), else_=0).asc()] if conflicts else []
    if boosts:
        ordered.append(sum(boosts).desc())
    return tuple(ordered)
