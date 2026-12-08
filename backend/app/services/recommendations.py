"""Explainable recommendation indicators; no reputation ratings or undisclosed salary estimates."""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.orm import Session

from app.api.job_contracts import RecommendationDimension, RecommendationScore
from app.db.jobs import Job
from app.domain.resume import canonical_skill
from app.repositories import accounts, jobs
from app.services.matching import experience_skill_proofs, skill_proofs


def context(
    db: Session, owner: UUID | None
) -> tuple[set[str] | None, dict[tuple[str, str], list[float]]]:
    profile = accounts.get_profile(db, owner) if owner else None
    skills = None
    if profile and profile.personalized_matching and profile.skills_in_matching:
        skills = set(skill_proofs(db, profile)) | {
            canonical_skill(name)[0] for name in experience_skill_proofs(profile)
        }
        if not skills:
            skills = None
    # Only the caller's visible jobs contribute salary comparisons.
    peers: dict[tuple[str, str], list[float]] = {}
    for low, high, currency, period in db.execute(
        jobs.visible_jobs(owner, "all")
        .with_only_columns(Job.salary_min, Job.salary_max, Job.salary_currency, Job.salary_period)
        .where(Job.is_listed, Job.salary_min > 0, Job.salary_max >= Job.salary_min)
    ):
        if currency and period:
            peers.setdefault((currency, period), []).append(float((low + high) / 2))
    return skills, peers


def recommendation_score(
    job: Job, status: str, skills: set[str] | None, peers: list[float]
) -> RecommendationScore:
    quality = None
    if job.company_name and job.source_url:
        quality = 20 + (30 if job.source_kind == "source_page" else 10)
        quality += 50 if status == "open_confirmed" else 20
    salary = None
    if (
        job.salary_currency
        and job.salary_period
        and job.salary_min is not None
        and job.salary_max is not None
        and 0 < job.salary_min <= job.salary_max
        and len(peers) >= 5
    ):
        midpoint = float((job.salary_min + job.salary_max) / 2)
        salary = round(
            100 * (sum(p < midpoint for p in peers) + 0.5 * peers.count(midpoint)) / len(peers), 1
        )
    match = None
    if skills is not None and job.skills:
        match = round(
            100 * sum(canonical_skill(s)[0] in skills for s in job.skills) / len(job.skills), 1
        )
    fresh = None
    if job.last_verified_at:
        days = max(0, (datetime.now(UTC) - job.last_verified_at).total_seconds() / 86400)
        fresh = round(max(0, 100 - days * 100 / 30), 1)
        if status != "open_confirmed":
            fresh = min(fresh, 40)
    dimensions = [
        RecommendationDimension(
            key="company",
            label="公司与来源可信度",
            weight=25,
            score=quality,
            explanation="按企业名称、岗位直达来源和核验状态计分；不是企业声誉或财务评级。",
        ),
        RecommendationDimension(
            key="salary",
            label="薪资水平",
            weight=20,
            score=salary,
            explanation=f"按可见同币种、同周期薪资区间中点的百分位计分，样本 {len(peers)} 条。"
            if salary is not None
            else "薪资、币种或计薪周期未披露，或可见同周期样本不足 5 条，不计入总分。",
        ),
        RecommendationDimension(
            key="resume",
            label="简历技能关联",
            weight=40,
            score=match,
            explanation="按当前允许参与匹配的技能证据与岗位技能覆盖计算；未体现不代表不会。"
            if match is not None
            else "未登录、未启用匹配、缺少个人技能证据或岗位技能，暂不计分。",
        ),
        RecommendationDimension(
            key="freshness",
            label="岗位时效",
            weight=15,
            score=fresh,
            explanation="依据最近核验时间，30 天线性衰减；未确认开放时最高 40 分。",
        ),
    ]
    weight = sum(d.weight for d in dimensions if d.score is not None)
    score = (
        round(sum(d.score * d.weight for d in dimensions if d.score is not None) / weight, 1)
        if weight
        else None
    )
    return RecommendationScore(score=score, available_weight=weight, dimensions=dimensions)
