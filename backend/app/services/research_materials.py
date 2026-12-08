from collections import defaultdict
from datetime import UTC, datetime
from uuid import UUID, uuid4

from pydantic import BaseModel
from sqlalchemy import func, or_, select, tuple_
from sqlalchemy.orm import Session

from app.api.research_contracts import (
    QuickAnswer,
    QuickQuestion,
    ReportBody,
    ResearchEvidence,
    ResearchFinding,
    ResearchMatch,
    ResearchReportDocument,
    ResearchRequest,
    ResearchSkills,
    ResearchSource,
    SnapshotRef,
)
from app.api.resume_contracts import SkillCheck
from app.db.jobs import Job, JobEvidence, JobSnapshot
from app.db.research import ClaimEvidence, ReportClaim, ResearchReport, ResearchRun, ResearchTask
from app.domain.accounts import AccountError
from app.domain.matching import DEGREE_LABELS, DEGREE_RANK, required_qualifications
from app.domain.research import RESEARCH_PROMPT_VERSION, ResearchFailure
from app.domain.research_skills import RESEARCH_SKILL_PATTERNS
from app.domain.resume import canonical_skill
from app.repositories import accounts, jobs
from app.services import matching

EMPLOYER_ALIASES = {
    "腾讯": ("腾讯", "tencent"),
    "字节跳动": ("字节跳动", "字节", "bytedance"),
    "阿里巴巴": ("阿里巴巴", "阿里云", "阿里", "alibaba"),
    "百度": ("百度", "baidu"),
    "华为": ("华为", "huawei"),
    "小红书": ("小红书", "xiaohongshu"),
    "米哈游": ("米哈游", "mihoyo"),
    "美团": ("美团", "meituan"),
    "京东": ("京东", "jingdong"),
    "网易": ("网易", "netease"),
}
TOPICS = (
    ("后端", "服务端"),
    ("前端", "Web 前端"),
    ("Agent", "大模型", "智能体"),
    ("数据工程", "数据开发"),
    ("嵌入式", "固件"),
    ("测试开发", "测试工程"),
)


class SearchScope(BaseModel):
    companies: list[str]
    keywords: list[str | None]


class EvidenceAnalysis(BaseModel):
    evidence: list[ResearchEvidence]
    findings: list[ResearchFinding]
    skills: list[ResearchSkills]


def employer_aliases(name: str) -> tuple[str, ...]:
    return next((terms for terms in EMPLOYER_ALIASES.values() if name.casefold() in terms), (name,))


def context(db: Session, owner: UUID, request: ResearchRequest) -> SearchScope:
    if request.job_ids:
        return SearchScope(companies=request.companies, keywords=[request.keyword])
    question = request.question.casefold()
    companies = request.companies or [
        company
        for company, aliases in EMPLOYER_ALIASES.items()
        if any(alias in question for alias in aliases)
    ]
    if not companies:
        defined = db.scalars(
            jobs.visible_jobs(owner, request.scope)
            .with_only_columns(Job.company_name)
            .where(Job.company_name.is_not(None))
            .distinct()
            .order_by(Job.company_name)
            .limit(300)
        )
        companies = [name for name in defined if len(name) >= 2 and name.casefold() in question]
    alternatives = next(
        (list(group) for group in TOPICS if any(term.casefold() in question for term in group)), []
    )
    if alternatives:
        alternatives.sort(key=lambda term: term.casefold() not in question)
    return SearchScope(
        companies=companies[:8],
        keywords=[request.keyword] if request.keyword else alternatives or [None],
    )


def discover(
    db: Session,
    owner: UUID,
    request: ResearchRequest,
    scope: SearchScope,
    index: int,
    maximum: int,
) -> list[SnapshotRef]:
    query = jobs.visible_jobs(owner, request.scope)
    if request.job_ids:
        query = query.where(Job.id.in_(request.job_ids))
        rows = {job.id: job.current_snapshot_id for job in db.scalars(query)}
        return [
            SnapshotRef(job_id=job, snapshot_id=rows[job]) for job in request.job_ids if job in rows
        ]
    query = query.where(Job.is_listed, Job.verification_status != "closed_confirmed")
    if scope.companies:
        query = query.where(
            or_(
                *(
                    jobs.literal_contains(Job.company_name, term)
                    for name in scope.companies
                    for term in employer_aliases(name)
                )
            )
        )
    if request.city:
        query = query.where(jobs.literal_contains(Job.location_text, request.city))
    if scope.keywords[index]:
        query = query.where(jobs.literal_contains(Job.search_text, scope.keywords[index]))
    recent = func.coalesce(Job.last_verified_at, Job.first_seen_at).desc()
    candidates = query.with_only_columns(
        Job.id.label("job_id"),
        Job.current_snapshot_id.label("snapshot_id"),
        func.row_number()
        .over(partition_by=Job.company_name, order_by=(recent, Job.id))
        .label("rank"),
        func.coalesce(Job.last_verified_at, Job.first_seen_at).label("recent"),
    ).subquery()
    rows = db.execute(
        select(candidates.c.job_id, candidates.c.snapshot_id)
        .order_by(candidates.c.rank, candidates.c.recent.desc(), candidates.c.job_id)
        .limit(maximum)
    )
    return [SnapshotRef(job_id=job, snapshot_id=snapshot) for job, snapshot in rows]


def permitted_snapshots(
    db: Session,
    owner: UUID,
    scope: str,
    refs: list[SnapshotRef],
) -> list[tuple[Job, JobSnapshot]]:
    if not refs:
        return []
    visible = jobs.visible_jobs(owner, scope).with_only_columns(Job.id)
    items = db.execute(
        select(Job, JobSnapshot)
        .join(JobSnapshot, JobSnapshot.job_id == Job.id)
        .where(
            Job.id.in_(visible),
            or_(
                Job.owner_user_id == owner,
                Job.shared_with_members.is_(False),
                JobSnapshot.version >= Job.member_shared_from_version,
            ),
            tuple_(Job.id, JobSnapshot.id).in_([(ref.job_id, ref.snapshot_id) for ref in refs]),
        )
    )
    found = {(job.id, snapshot.id): (job, snapshot) for job, snapshot in items}
    return [
        found[(ref.job_id, ref.snapshot_id)]
        for ref in refs
        if (ref.job_id, ref.snapshot_id) in found
    ]


def _source(job: Job, snapshot: JobSnapshot) -> ResearchSource:
    properties = snapshot.extracted_fields
    current = job.current_snapshot_id == snapshot.id
    return ResearchSource(
        job_id=job.id,
        snapshot_id=snapshot.id,
        company=properties.get("company_name"),
        title=properties.get("title") or job.title,
        location=properties.get("location_text"),
        source_url=snapshot.source_url,
        snapshot_version=snapshot.version,
        captured_at=snapshot.fetched_at,
        last_verified_at=job.last_verified_at if current else None,
        verification_status=jobs.verification_label(job, datetime.now(UTC)) if current else "stale",
    )


def sources(db: Session, owner: UUID, scope: str, refs: list[SnapshotRef]) -> list[ResearchSource]:
    return [_source(job, snapshot) for job, snapshot in permitted_snapshots(db, owner, scope, refs)]


def _evidence(
    db: Session, snapshot_ids: list[UUID], *, fields: tuple[str, ...]
) -> list[ResearchEvidence]:
    if not snapshot_ids:
        return []
    rows = (
        select(
            JobEvidence.id,
            JobEvidence.job_id,
            JobEvidence.snapshot_id,
            JobEvidence.field_name.label("field"),
            func.left(JobEvidence.source_excerpt, 2000).label("excerpt"),
            func.row_number()
            .over(
                partition_by=(JobEvidence.snapshot_id, JobEvidence.field_name),
                order_by=(JobEvidence.char_start.nulls_last(), JobEvidence.id),
            )
            .label("rank"),
        )
        .where(
            JobEvidence.snapshot_id.in_(snapshot_ids),
            JobEvidence.review_status != "rejected",
            JobEvidence.field_name.in_(fields),
        )
        .subquery()
    )
    return [
        ResearchEvidence(
            id=row.id,
            job_id=row.job_id,
            snapshot_id=row.snapshot_id,
            field=row.field,
            excerpt=row.excerpt,
        )
        for row in db.execute(
            select(rows).where(rows.c.rank <= 35).order_by(rows.c.rank, rows.c.field, rows.c.id)
        )
    ]


def analyze(db: Session, owner: UUID, scope: str, refs: list[SnapshotRef]) -> EvidenceAnalysis:
    pool = permitted_snapshots(db, owner, scope, refs)
    evidence = _evidence(
        db,
        [snapshot.id for _, snapshot in pool],
        fields=(
            "skills",
            "requirements",
            "responsibilities",
            "degree_requirement",
            "graduation_year",
            "min_experience_months",
        ),
    )
    by_snapshot = defaultdict(list)
    for row in evidence:
        by_snapshot[row.snapshot_id].append(row)
    findings = []
    occurrences = defaultdict(dict)
    degrees: dict[str, UUID] = {}
    company_names = {
        job.id: snapshot.extracted_fields.get("company_name") for job, snapshot in pool
    }
    for _, snapshot in pool:
        rows = by_snapshot[snapshot.id]
        for requirement in required_qualifications(
            snapshot.extracted_fields.get("requirements") or []
        ):
            if requirement.field != "education_level":
                continue
            label = next(
                (
                    DEGREE_LABELS[key]
                    for key, rank in DEGREE_RANK.items()
                    if rank == requirement.target
                ),
                None,
            )
            supporting = next(
                (
                    row
                    for row in rows
                    if row.field in {"degree_requirement", "requirements"}
                    and requirement.source in row.excerpt
                ),
                None,
            )
            if label and supporting:
                degrees.setdefault(label, supporting.id)
        selected = sorted(
            rows,
            key=lambda item: (
                item.field not in {"degree_requirement", "graduation_year", "min_experience_months"}
            ),
        )
        cited = set()
        for row in selected:
            if row.field not in {"skills", "responsibilities"} and row.excerpt not in cited:
                cited.add(row.excerpt)
                findings.append(
                    ResearchFinding(
                        key=f"jd-{row.id}",
                        kind="source_fact",
                        text=f"JD 原文：{row.excerpt}",
                        evidence_ids=[row.id],
                    )
                )
            if len(cited) >= 3:
                break
        if not cited and selected:
            row = selected[0]
            findings.append(
                ResearchFinding(
                    key=f"jd-{row.id}",
                    kind="source_fact",
                    text=f"JD 原文：{row.excerpt}",
                    evidence_ids=[row.id],
                )
            )
        for row in rows:
            if row.field not in {"skills", "requirements", "responsibilities"}:
                continue
            for skill, pattern in RESEARCH_SKILL_PATTERNS.items():
                if pattern.search(row.excerpt):
                    occurrences[skill].setdefault(row.job_id, row.id)
    skills = sorted(
        (
            ResearchSkills(
                skill=skill,
                job_count=len(postings),
                company_count=len({company_names[j] for j in postings if company_names[j]}),
                evidence_ids=list(postings.values()),
            )
            for skill, postings in occurrences.items()
        ),
        key=lambda skill: (-skill.job_count, -skill.company_count, skill.skill),
    )[:12]
    if len(degrees) > 1:
        findings.append(
            ResearchFinding(
                key="degree-comparison",
                kind="derived_inference",
                text=f"样本中明确的最低学历存在差异，涉及{'、'.join(degrees)}等条件。",
                evidence_ids=list(degrees.values()),
            )
        )
    for index, item in enumerate(skills[:4]):
        count = (
            f"其中可识别企业 {item.company_count} 家" if item.company_count else "企业名称未确认"
        )
        findings.append(
            ResearchFinding(
                key=f"skill-{index}",
                kind="derived_inference",
                text=f"{item.skill} 在本次样本的 {item.job_count} 条 JD 中被提及，{count}。",
                evidence_ids=item.evidence_ids,
            )
        )
        if index < 3:
            findings.append(
                ResearchFinding(
                    key=f"action-{index}",
                    kind="learning_recommendation",
                    text=(
                        f"围绕 {item.skill} 选一个可复现的小任务，"
                        "整理实现步骤、验证结果和方案取舍，准备面试时举例。"
                    ),
                    evidence_ids=item.evidence_ids,
                )
            )
    for _, snapshot in pool:
        responsibility = next(
            (e for e in evidence if e.snapshot_id == snapshot.id and e.field == "responsibilities"),
            None,
        )
        if responsibility:
            findings.append(
                ResearchFinding(
                    key=f"work-{responsibility.id}",
                    kind="source_fact",
                    text=f"JD 原文：{responsibility.excerpt}",
                    evidence_ids=[responsibility.id],
                )
            )
    used = {eid for item in findings for eid in item.evidence_ids} | {
        eid for item in skills for eid in item.evidence_ids
    }
    return EvidenceAnalysis(
        findings=findings, skills=skills, evidence=[row for row in evidence if row.id in used]
    )


def compare_profile(
    db: Session,
    owner: UUID,
    scope: str,
    refs: list[SnapshotRef],
) -> tuple[int | None, list[ResearchMatch]]:
    profile = accounts.get_profile(db, owner)
    if not profile:
        return None, []
    matches = []
    for job, snapshot in permitted_snapshots(db, owner, scope, refs):
        eligibility, check, skill_checks, gaps = matching.compare_snapshot(db, profile, snapshot)
        if profile.skills_in_matching:
            proofs = matching.skill_proofs(db, profile)
            experiences = matching.experience_skill_proofs(profile, RESEARCH_SKILL_PATTERNS)
            excerpts = db.scalars(
                select(JobEvidence.source_excerpt).where(
                    JobEvidence.snapshot_id == snapshot.id,
                    JobEvidence.review_status != "rejected",
                    JobEvidence.field_name.in_(["skills", "requirements", "responsibilities"]),
                )
            ).all()
            for name, pattern in RESEARCH_SKILL_PATTERNS.items():
                if any(s.name == name for s in skill_checks):
                    continue
                excerpt = next((e[:2000] for e in excerpts if pattern.search(e[:2000])), None)
                if excerpt:
                    proof = proofs.get(canonical_skill(name)[0])
                    skill_checks.append(
                        SkillCheck(
                            name=name,
                            source=proof.evidence_type if proof else None,
                            jd_excerpt=excerpt,
                            experience_evidence=experiences.get(name),
                        )
                    )
            gaps = [
                s.name for s in skill_checks if s.source is None and s.experience_evidence is None
            ]
        matches.append(
            ResearchMatch(
                job_id=job.id,
                snapshot_id=snapshot.id,
                eligibility=eligibility,
                conditions=check,
                gaps=gaps,
                skills=skill_checks,
            )
        )
    return profile.profile_version, matches


def validate_report(db: Session, owner: UUID, body: ReportBody) -> None:
    snapshots = {(item.job_id, item.snapshot_id) for item in body.sources}
    visible = permitted_snapshots(db, owner, body.scope, body.sources)
    if not snapshots or {(job.id, snapshot.id) for job, snapshot in visible} != snapshots:
        raise ResearchFailure("RESEARCH_SOURCE_UNAVAILABLE")
    evidence = {row.id: row for row in body.evidence}
    actual = {
        row.id: row
        for row in db.scalars(
            select(JobEvidence).where(
                JobEvidence.id.in_(evidence), JobEvidence.review_status != "rejected"
            )
        )
    }
    if set(actual) != set(evidence) or any(
        (row.job_id, row.snapshot_id) not in snapshots
        or not 1 <= len(row.excerpt) <= 2000
        or row.excerpt != actual[key].source_excerpt[: len(row.excerpt)]
        or row.job_id != actual[key].job_id
        or row.snapshot_id != actual[key].snapshot_id
        for key, row in evidence.items()
    ):
        raise ResearchFailure("RESEARCH_EVIDENCE_UNAVAILABLE")
    if not body.findings or not any(row.kind == "source_fact" for row in body.findings):
        raise ResearchFailure("RESEARCH_NO_EVIDENCE")
    if any(
        not row.evidence_ids or not set(row.evidence_ids) <= evidence.keys()
        for row in [*body.findings, *body.skills]
    ):
        raise ResearchFailure("RESEARCH_EVIDENCE_UNAVAILABLE")
    for finding in body.findings:
        if finding.kind != "source_fact":
            continue
        if (
            len(finding.evidence_ids) != 1
            or finding.text != f"JD 原文：{evidence[finding.evidence_ids[0]].excerpt}"
        ):
            raise ResearchFailure("RESEARCH_EVIDENCE_UNAVAILABLE")
    from app.services.research_decision import validate_decision

    validate_decision(body)


def publish_report(db: Session, run: ResearchRun, body: ReportBody, model_id: str | None) -> None:
    from app.services.admin import count_event

    validate_report(db, run.user_id, body)
    output = run.research_input["requested_output"]
    title = {
        "career_report": "求职决策与准备报告",
        "job_comparison": "岗位对比与取舍报告",
        "skill_gap": "证据缺口与行动报告",
    }[output]
    company_count = len({item.company for item in body.sources if item.company})
    summary = (
        body.decision.summary
        if body.decision
        else f"本次纳入 {len(body.sources)} 条岗位快照，覆盖 {company_count} 家可识别企业。"
    )
    row = ResearchReport(
        id=uuid4(),
        run_id=run.id,
        user_id=run.user_id,
        title=title,
        summary=summary,
        report_body=body.model_dump(mode="json"),
        snapshot_ids=[str(item.snapshot_id) for item in body.sources],
        profile_version=body.profile_version,
        model_id=model_id,
        prompt_version=RESEARCH_PROMPT_VERSION,
        graph_version=run.graph_version,
    )
    db.add(row)
    count_event(db, "report_saved")
    db.flush()
    for finding in body.findings:
        claim = ReportClaim(
            id=uuid4(),
            report_id=row.id,
            claim_key=finding.key,
            claim_text=finding.text,
            claim_kind=finding.kind,
            validation_status="accepted",
        )
        db.add(claim)
        db.flush()
        db.add_all(
            ClaimEvidence(claim_id=claim.id, evidence_id=key, relation_type="supports")
            for key in finding.evidence_ids
        )


def read_report(db: Session, owner: UUID, run: ResearchRun) -> ResearchReportDocument:
    row = db.scalar(
        select(ResearchReport).where(
            ResearchReport.run_id == run.id, ResearchReport.user_id == owner
        )
    )
    if not row:
        raise AccountError(404, "REPORT_NOT_FOUND", "此任务暂无完整报告。")
    body = ReportBody.model_validate(row.report_body)
    summary = row.summary
    try:
        validate_report(db, owner, body)
    except ResearchFailure as exc:
        raise AccountError(409, exc.code, "报告部分来源已不可访问，请重新发起研究。") from exc
    if body.profile_version is not None:
        profile = accounts.get_profile(db, owner)
        if not profile or profile.profile_version != body.profile_version:
            body.matches = []
            body.decision = None
            summary = "档案已更新，旧版个人投递建议已隐藏。请重新研究以获取当前建议。"
            body.limitations.append("档案版本已更新，旧版个人匹配信息已隐藏。")
    return ResearchReportDocument(
        **body.model_dump(),
        id=row.id,
        run_id=run.id,
        question=run.research_input["question"],
        title=row.title,
        summary=summary,
        generated_at=row.generated_at,
        graph_version=row.graph_version,
        prompt_version=row.prompt_version,
        model_id=row.model_id,
    )


def partial_sources(db: Session, owner: UUID, run: ResearchRun) -> list[ResearchSource]:
    if not run.research_input:
        return []
    tasks = db.scalars(
        select(ResearchTask)
        .where(
            ResearchTask.run_id == run.id,
            ResearchTask.stage == "discovery",
            ResearchTask.status == "completed",
        )
        .order_by(ResearchTask.finished_at)
    )
    refs = {}
    for task in tasks:
        for item in (task.result_summary or {}).get("refs", []):
            ref = SnapshotRef.model_validate(item)
            refs[ref.job_id] = ref
    return sources(db, owner, run.research_input["scope"], list(refs.values()))


def quick_answer(db: Session, owner: UUID, query: QuickQuestion) -> QuickAnswer:
    job = jobs.visible_job(db, query.job_id, owner)
    snapshot = jobs.get_snapshot(db, query.job_id, job.current_snapshot_id) if job else None
    if not job or not snapshot:
        raise AccountError(404, "JOB_NOT_FOUND", "找不到当前账号可查看的岗位。")
    question = query.question.casefold()
    fields = ("requirements", "responsibilities", "skills")
    for tokens, selection in (
        (("薪资", "工资", "salary", "待遇"), ("salary_min", "salary_max")),
        (
            ("学历", "届", "毕业", "工作经验", "资格"),
            ("degree_requirement", "graduation_year", "min_experience_months", "requirements"),
        ),
        (("技能", "技术栈", "stack"), ("skills", "requirements")),
        (("职责", "负责", "做什么"), ("responsibilities",)),
    ):
        if any(token in question for token in tokens):
            fields = selection
            break
    evidence = _evidence(db, [snapshot.id], fields=fields)[:6]
    return QuickAnswer(
        source=_source(job, snapshot),
        evidence=evidence,
        findings=[
            ResearchFinding(
                key=f"jd-{row.id}", kind="source_fact", text=row.excerpt, evidence_ids=[row.id]
            )
            for row in evidence
        ],
        limitations=["当前快照未提供可引用的相关说明。"] if not evidence else [],
    )
