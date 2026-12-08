import re
from collections import defaultdict
from datetime import UTC, datetime
from graphlib import CycleError, TopologicalSorter
from hashlib import sha256
from uuid import UUID

from sqlalchemy import delete, select, text
from sqlalchemy.orm import Session

from app.api.learning_contracts import (
    CurriculumChange,
    FeedbackInput,
    FeedbackTicket,
    Qualification,
    Resource,
    SkillEvidence,
    SkillGraph,
    SkillInfo,
    SkillNode,
    SkillOrigin,
    Target,
)
from app.api.research_contracts import SnapshotRef
from app.db.jobs import Job, JobEvidence
from app.db.learning import LearningResource, Skill, SkillFeedback, SkillPrerequisite, SkillResource
from app.db.research import ResearchReport, ResearchRun
from app.domain.accounts import AccountError
from app.domain.jobs import searchable
from app.repositories import jobs
from app.services import job_actions, research_materials

DIRECTIONS = {
    "backend": ("python", "sql", "fastapi", "redis", "git"),
    "frontend": ("javascript", "typescript", "vue", "git"),
    "data": ("python", "sql", "postgres", "kafka"),
    "agent": ("agent", "langgraph", "pytorch", "observability"),
    "infrastructure": ("linux", "docker", "kubernetes", "observability"),
}
PREFERRED = re.compile(r"优先|加分|preferred|nice.to.have|bonus|非必须|可选", re.I)
OPTIONAL_HEADING = re.compile(r"^(?:加分项|优先条件|preferred qualifications)[:：]?", re.I)
SECTION_HEADING = re.compile(
    r"^[ \t]*(加分项|优先条件|preferred qualifications|岗位职责|工作职责|任职要求|职位要求|"
    r"岗位要求|任职资格|福利待遇|responsibilities|requirements)[ \t]*[:：]?[ \t]*$",
    re.I | re.M,
)
CLAUSE = re.compile(r"[^；;。！!？?，,\n]+")
RANK = {"required": 0, "preferred": 1, "mentioned": 2, "prerequisite": 3, "recommended": 4}
QUALIFICATIONS = {
    "degree_requirement": "学历",
    "graduation_year": "毕业届别",
    "min_experience_months": "工作经验",
}


def require_skill(db: Session, skill_id: UUID) -> Skill:
    row = db.get(Skill, skill_id)
    if row is None:
        raise AccountError(404, "SKILL_NOT_FOUND", "找不到该知识点。")
    return row


def taxonomy(db: Session) -> tuple[dict[UUID, Skill], dict[UUID, list[UUID]]]:
    entries = {row.id: row for row in db.scalars(select(Skill).order_by(Skill.code))}
    dependencies = {identifier: [] for identifier in entries}
    for item in db.scalars(
        select(SkillPrerequisite).order_by(SkillPrerequisite.prerequisite_skill_id)
    ):
        dependencies[item.skill_id].append(item.prerequisite_skill_id)
    return entries, dependencies


def skills(db: Session) -> list[SkillInfo]:
    return [
        SkillInfo.model_validate(row)
        for row in db.scalars(select(Skill).order_by(Skill.category, Skill.code))
    ]


def resources(db: Session, skill_id: UUID) -> list[Resource]:
    query = (
        select(LearningResource)
        .join(SkillResource, SkillResource.resource_id == LearningResource.id)
        .where(
            SkillResource.skill_id == skill_id,
            LearningResource.review_status == "approved",
        )
        .order_by(LearningResource.title)
    )
    return [Resource.model_validate(row) for row in db.scalars(query)]


def target_refs(db: Session, owner: UUID, target: Target) -> list[SnapshotRef]:
    if target.direction:
        return []
    if target.saved_jobs:
        rows = job_actions.saved_targets(db, owner, 20)
        if not rows:
            raise AccountError(422, "NO_SAVED_JOBS", "当前没有可用于学习的收藏岗位。")
        return [SnapshotRef(job_id=job, snapshot_id=snapshot) for job, snapshot, _ in rows]
    if target.report_id:
        run = db.scalar(
            select(ResearchRun)
            .join(ResearchReport, ResearchReport.run_id == ResearchRun.id)
            .where(
                ResearchReport.id == target.report_id,
                ResearchReport.user_id == owner,
                ResearchRun.user_id == owner,
            )
        )
        if not run:
            raise AccountError(404, "REPORT_NOT_FOUND", "找不到该研究报告。")
        return research_materials.read_report(db, owner, run).sources
    current = {
        row.id: row
        for row in db.scalars(jobs.visible_jobs(owner).where(Job.id.in_(target.job_ids)))
    }
    if set(current) != set(target.job_ids):
        raise AccountError(404, "JOB_NOT_FOUND", "无法读取一个或多个岗位。")
    refs = [
        SnapshotRef(job_id=key, snapshot_id=target.snapshot_id or current[key].current_snapshot_id)
        for key in target.job_ids
    ]
    if len(research_materials.permitted_snapshots(db, owner, "all", refs)) != len(refs):
        raise AccountError(404, "SNAPSHOT_NOT_FOUND", "找不到可查看的岗位快照。")
    return refs


def _patterns(entries: dict[UUID, Skill]) -> dict[UUID, re.Pattern]:
    return {
        key: re.compile(
            r"(?<![\w+.#])(?:"
            + "|".join(re.escape(term) for term in [row.name, *row.aliases])
            + r")(?![\w+.#])",
            re.ASCII | re.I,
        )
        for key, row in entries.items()
    }


def _optional_sections(description: str) -> list[tuple[int, int]]:
    headings = list(SECTION_HEADING.finditer(description))
    return [
        (
            heading.end(),
            headings[index + 1].start() if index + 1 < len(headings) else len(description),
        )
        for index, heading in enumerate(headings)
        if OPTIONAL_HEADING.match(heading[1])
    ]


def _quote(
    row: JobEvidence, fragment: re.Match, mandatory: bool, spans: list[tuple[int, int]]
) -> SkillEvidence:
    clause = fragment.group()
    # Preserve original spans, including whitespace if present in the archived source.
    start = row.char_start + fragment.start() if row.char_start is not None else None
    optional = start is not None and any(lower <= start < upper for lower, upper in spans)
    origin = (
        "preferred"
        if optional or PREFERRED.search(clause) or OPTIONAL_HEADING.match(row.source_excerpt)
        else ("required" if mandatory else "mentioned")
    )
    return SkillEvidence(
        evidence_id=row.id,
        job_id=row.job_id,
        snapshot_id=row.snapshot_id,
        excerpt=clause[:500],
        origin=origin,
        char_start=start,
        char_end=start + min(len(clause), 500) if start is not None else None,
    )


def graph(db: Session, owner: UUID, target: Target) -> SkillGraph:
    entries, dependencies = taxonomy(db)
    patterns = _patterns(entries)
    refs = target_refs(db, owner, target)
    selected: dict[UUID, SkillOrigin] = {}
    evidence: dict[UUID, dict[tuple, SkillEvidence]] = defaultdict(dict)
    qualifications = {}
    if refs:
        pinned = research_materials.permitted_snapshots(db, owner, "all", refs)
        optional = {
            snapshot.id: _optional_sections(snapshot.extracted_fields.get("description", ""))
            for _, snapshot in pinned
        }
        query = (
            select(JobEvidence)
            .where(
                JobEvidence.snapshot_id.in_(optional),
                JobEvidence.review_status != "rejected",
                JobEvidence.field_name.in_(
                    ("requirements", "responsibilities", "skills", *QUALIFICATIONS)
                ),
            )
            .order_by(
                JobEvidence.snapshot_id,
                JobEvidence.field_name,
                JobEvidence.char_start,
                JobEvidence.id,
            )
        )
        for row in db.scalars(query):
            spans = optional[row.snapshot_id]
            for fragment in CLAUSE.finditer(row.source_excerpt):
                if row.field_name in QUALIFICATIONS:
                    quoted = _quote(row, fragment, True, spans)
                    qualifications.setdefault(
                        (row.snapshot_id, row.field_name, quoted.excerpt),
                        Qualification(label=QUALIFICATIONS[row.field_name], evidence=quoted),
                    )
                    continue
                for key, pattern in patterns.items():
                    if not pattern.search(fragment.group()):
                        continue
                    quoted = _quote(row, fragment, row.field_name == "requirements", spans)
                    previous = selected.get(key)
                    if previous is None or RANK[quoted.origin] < RANK[previous]:
                        selected[key] = quoted.origin
                    evidence[key].setdefault(
                        (quoted.snapshot_id, quoted.origin, quoted.excerpt.strip()), quoted
                    )
    elif target.direction:
        selected.update(
            (key, "recommended")
            for key, row in entries.items()
            if row.code in DIRECTIONS[target.direction]
        )
    stack = list(selected)
    while stack:
        for parent in dependencies[stack.pop()]:
            if parent not in selected:
                selected[parent] = "prerequisite"
                stack.append(parent)
    order = tuple(
        TopologicalSorter(
            {
                key: dependencies[key]
                for key in sorted(
                    selected, key=lambda key: (RANK[selected[key]], entries[key].code)
                )
            }
        ).static_order()
    )
    version = sha256(
        "|".join(f"{item.code}:{item.version}" for item in entries.values()).encode()
    ).hexdigest()[:12]
    return SkillGraph(
        nodes=[
            SkillNode(
                **SkillInfo.model_validate(entries[key]).model_dump(),
                origin=selected[key],
                prerequisites=dependencies[key],
                evidence=sorted(evidence[key].values(), key=lambda row: RANK[row.origin])[:25],
            )
            for key in order
        ],
        sources=research_materials.sources(db, owner, "all", refs),
        qualifications=list(qualifications.values())[:40],
        dictionary_version=version,
    )


def related_jobs(db: Session, owner: UUID, entry: Skill):
    matches = db.scalars(
        jobs.visible_jobs(owner)
        .where(Job.is_listed, Job.skills.contains([entry.name]))
        .order_by(Job.first_seen_at.desc(), Job.id)
        .limit(8)
    )
    return research_materials.sources(
        db,
        owner,
        "all",
        [SnapshotRef(job_id=row.id, snapshot_id=row.current_snapshot_id) for row in matches],
    )


def update_skill(db: Session, identifier: UUID, change: CurriculumChange) -> SkillInfo:
    db.execute(text("SELECT pg_advisory_xact_lock(7420526006)"))
    entries, dependencies = taxonomy(db)
    entry = require_skill(db, identifier)
    if entry.version != change.expected_version:
        raise AccountError(409, "SKILL_VERSION_CONFLICT", "词典已经更新，请刷新后重试。")
    desired = list(dict.fromkeys(change.prerequisites))
    if set(desired) - entries.keys():
        raise AccountError(422, "UNKNOWN_PREREQUISITE", "指定了未收录的前置知识。")
    dependencies[identifier] = desired
    try:
        tuple(TopologicalSorter(dependencies).static_order())
    except CycleError as exc:
        raise AccountError(422, "SKILL_CYCLE", "前置知识之间不能形成循环。") from exc
    reserved = {
        searchable(term)
        for key, other in entries.items()
        if key != identifier
        for term in (other.name, *other.aliases)
    }
    if any(searchable(term) in reserved for term in change.aliases):
        raise AccountError(409, "SKILL_ALIAS_CONFLICT", "别名已关联其他知识点。")
    entry.aliases = list(dict.fromkeys(change.aliases))
    entry.version += 1
    db.execute(delete(SkillPrerequisite).where(SkillPrerequisite.skill_id == identifier))
    db.add_all(SkillPrerequisite(skill_id=identifier, prerequisite_skill_id=key) for key in desired)
    return SkillInfo.model_validate(entry)


def feedback(db: Session, owner: UUID, skill_id: UUID, body: FeedbackInput) -> FeedbackTicket:
    require_skill(db, skill_id)
    if body.evidence_id and not db.scalar(
        select(JobEvidence.id).where(
            JobEvidence.id == body.evidence_id,
            JobEvidence.job_id.in_(jobs.visible_jobs(owner).with_only_columns(Job.id)),
        )
    ):
        raise AccountError(404, "EVIDENCE_NOT_FOUND", "找不到可查看的 JD 证据。")
    row = SkillFeedback(
        user_id=owner, skill_id=skill_id, evidence_id=body.evidence_id, message=body.message
    )
    db.add(row)
    db.flush()
    return FeedbackTicket.model_validate(row)


def review_feedback(db: Session, identifier: UUID) -> FeedbackTicket:
    row = db.get(SkillFeedback, identifier, with_for_update=True)
    if row is None:
        raise AccountError(404, "FEEDBACK_NOT_FOUND", "找不到该反馈。")
    row.resolved_at = row.resolved_at or datetime.now(UTC)
    return FeedbackTicket.model_validate(row)
