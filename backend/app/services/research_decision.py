"""Pinned, source-backed decisions. Model commentary cannot change eligibility or ranking."""

import json
import re
from collections import Counter
from uuid import UUID

from app.api.research_contracts import (
    CareerDecision,
    JobDecision,
    PreparationAction,
    ReportBody,
    ResearchNarrative,
    ResearchRequest,
    SkillPriority,
)
from app.db.accounts import Profile
from app.db.jobs import JobSnapshot
from app.domain.research import ResearchFailure
from app.domain.research_skills import RESEARCH_SKILL_PATTERNS

ALTERNATIVE = re.compile(r"至少[一1](?:门|种)|任[一意](?:门|种)?|之一|\bone of\b|\beither\b", re.I)
OPTIONAL = re.compile(
    r"[^，,；;。（(]*(?:优先|加分|更佳|preferred|bonus)(?:[（(][^）)]*[）)])?", re.I
)
SCHEDULE = re.compile(
    r"每周.{0,12}[天日]|(?:持续|连续|至少).{0,10}[月周]|实习.{0,8}[月周]|(?:立即|尽快).{0,5}到岗"
)
LANGUAGES = {"Python", "Go", "Java", "C++", "C#", "Rust", "JavaScript", "TypeScript", "Scala"}


def preparation_gaps(
    fields: dict, missing: list[str], supported: list[str]
) -> tuple[list[str], list[str]]:
    """An explicit alternative is a choice; optional mentions are not mandatory gaps."""
    excluded: set[str] = set()
    notes = []
    for requirement in fields.get("requirements") or []:
        for clause in re.split(r"[；;。\n]", requirement):
            names = [
                name for name, pattern in RESEARCH_SKILL_PATTERNS.items() if pattern.search(clause)
            ]
            names.sort(key=lambda name: RESEARCH_SKILL_PATTERNS[name].search(clause).start())
            alternatives = names if ALTERNATIVE.search(clause) else []
            if alternatives and "编程语言" in clause:
                alternatives = [n for n in alternatives if n in LANGUAGES]
            if not alternatives and "/" in clause and "语言" in clause:
                alternatives = [n for n in names if n in LANGUAGES]
                if len(alternatives) < 2:
                    alternatives = []
            if alternatives:
                covered = [n for n in alternatives if n in supported]
                selected = (
                    covered[0] if covered else next((n for n in alternatives if n in missing), None)
                )
                excluded.update(n for n in alternatives if n != selected or covered)
                notes.append(
                    f"任选条件：{' / '.join(alternatives)}；"
                    + (
                        f"档案已有{covered[0]}证据，请核实熟练度，不需将同组全部补齐。"
                        if covered
                        else (
                            f"如选择{selected or '其中一项'}作为准备方向，"
                            "可用其他符合原文的选项替代。"
                        )
                    )
                )
            for optional in OPTIONAL.finditer(clause):
                names_optional = [
                    name
                    for name, pattern in RESEARCH_SKILL_PATTERNS.items()
                    if pattern.search(optional.group())
                ]
                excluded.update(names_optional)
                if names_optional:
                    notes.append(f"原文加分项：{'、'.join(names_optional)}；不作为必须补齐的技能。")
    return [name for name in missing if name not in excluded], list(dict.fromkeys(notes))


SKILL_PRACTICE = {
    "Python": (
        "实现带超时、重试和日志的服务模块",
        "可运行代码、pytest正常与异常路径测试、运行命令",
    ),
    "Java": ("实现一个有事务和幂等约束的业务接口", "接口代码、单元测试、并发请求结果与设计取舍"),
    "C++": (
        "实现有资源管理和线程同步的模块，并验证边界行为",
        "可运行代码、资源与线程安全测试、调试记录和方案取舍",
    ),
    "Spring Boot": ("完成鉴权、校验与事务处理的接口", "接口文档、权限测试、事务回滚测试与启动说明"),
    "FastAPI": ("完成有鉴权、输入校验与错误处理的API", "OpenAPI文档、权限隔离测试与一条启动命令"),
    "PostgreSQL": ("为目标查询建立索引并验证事务边界", "EXPLAIN前后对照、并发事务实验与选择理由"),
    "MySQL": ("复现一次慢查询并验证索引与事务方案", "执行计划对照、测试数据和并发事务实验"),
    "SQL": ("完成关联、聚合查询并解释执行计划", "可复现SQL、测试数据、正确性校验与执行计划"),
    "Redis": ("实现缓存过期与幂等控制并验证并发行为", "缓存策略代码、并发验证记录、失败与恢复说明"),
    "Docker": (
        "让项目能够一条命令启动并检查健康状态",
        "Dockerfile/Compose、环境变量示例和健康检查",
    ),
    "Kubernetes": ("验证服务健康检查、滚动更新与回滚", "部署配置、发布及回滚步骤、资源限制说明"),
    "Vue": ("完成带筛选、分页、加载与错误状态的页面", "可运行页面、交互测试与关键状态截图"),
    "React": ("完成带筛选、分页、加载与错误状态的页面", "可运行页面、交互测试与关键状态截图"),
    "RAG": ("搭建检索问答并对比召回与重排效果", "固定评测集、基线对照、失败样本与优化记录"),
    "LangGraph": (
        "实现有状态、工具约束与断点恢复的Agent",
        "状态定义、恢复测试、工具失败与超时演示",
    ),
    "MCP": ("实现受控工具接口并验证输入与访问权限", "工具Schema、越权与参数校验测试、调用示例"),
    "SSE": ("实现可恢复的事件流并验证断线续读", "事件ID、断线重连测试与重复事件处理记录"),
}


def _salary(fields: dict) -> str | None:
    low, high = fields.get("salary_min"), fields.get("salary_max")
    currency, period = fields.get("salary_currency"), fields.get("salary_period")
    if (low is None and high is None) or not currency or not period:
        return None
    return (
        f"{low if low is not None else '?'}–{high if high is not None else '?'} {currency}/{period}"
    )


def build_decision(
    body: ReportBody,
    request: ResearchRequest,
    snapshots: dict[UUID, JobSnapshot],
    profile: Profile | None,
) -> CareerDecision:
    used = profile is not None and request.include_profile and body.profile_version is not None
    matches = {m.job_id: m for m in body.matches} if used else {}
    citations = {e.id: e for e in body.evidence}
    board = []
    for source in body.sources:
        fields = snapshots[source.snapshot_id].extracted_fields
        match = matches.get(source.job_id)
        skill_names = [
            s.skill
            for s in body.skills
            if any(citations[e].job_id == source.job_id for e in s.evidence_ids)
        ]
        supporting = (
            [s.name for s in match.skills if s.source or s.experience_evidence] if match else []
        )
        missing, requirement_notes = preparation_gaps(
            fields, match.gaps if match else [], supporting
        )
        blockers = (
            [
                f"{c.label}：{c.jd_excerpt or '请核对原文'}"
                for c in match.conditions
                if c.status == "ineligible"
            ]
            if match
            else []
        )
        questions = (
            [
                f"核实{c.label}：{c.jd_excerpt or '当前证据不足'}"
                for c in match.conditions
                if c.status == "unknown"
            ]
            if match
            else []
        )
        schedules = [r for r in fields.get("requirements") or [] if SCHEDULE.search(r)]
        if schedules:
            questions.insert(0, "确认能满足到岗与实习时长要求：" + "；".join(schedules)[:240])
        if source.verification_status != "open_confirmed":
            questions.insert(0, "确认官网仍接受投递，以及具体招聘批次和截止时间")
        if not fields.get("graduation_year"):
            questions.append("确认接受的毕业届别与毕业时间范围")
        if not fields.get("employment_type"):
            questions.append("确认招聘类别，实习是否有明确的转正安排")
        salary = _salary(fields)
        if salary is None:
            questions.append("薪资未披露；向招聘方确认计薪周期、税前范围和补贴口径")
        if not source.location:
            questions.append("确认具体工作城市与到岗方式")
        preference_mismatch = False
        if (
            used
            and profile.preferred_locations
            and source.location
            and not any(city in source.location for city in profile.preferred_locations)
        ):
            preference_mismatch = True
            questions.append("与已填写意向城市不同，请确认是否接受异地")
        recruitment = fields.get("employment_type")
        recruitment = (
            "internship"
            if recruitment in {"daily_internship", "conversion_internship"}
            else recruitment
        )
        targets = (profile.target_recruitment_types or []) if used else []
        if targets and recruitment and recruitment not in targets:
            preference_mismatch = True
            questions.append("与已填写意向招聘类型不同，请确认是否接受该类岗位")
        if (
            used
            and profile.target_categories
            and fields.get("category")
            and fields["category"] not in profile.target_categories
        ):
            preference_mismatch = True
            questions.append("与已填写意向方向不同，请确认是否考虑跨方向投递")
        if source.verification_status == "closed_confirmed" or blockers:
            recommendation, reason = (
                "deprioritize",
                "存在已识别的资格冲突或岗位已确认关闭，先核实是否有适合的同类批次。",
            )
        elif not used:
            recommendation, reason = (
                "compare_only",
                "未使用有效个人档案；这里只对比岗位，不能判断你是否适合投递。",
            )
        elif (
            not match
            or match.eligibility == "unknown"
            or source.verification_status != "open_confirmed"
            or schedules
        ):
            recommendation, reason = (
                "verify_first",
                "先补齐资格或开放状态信息，再决定是否投入准备时间。",
            )
        elif not profile.skills_in_matching or not match.skills:
            recommendation, reason = (
                "verify_first",
                "已识别资格可对照，但当前没有可用的岗位技能对照，需先确认技术要求与匹配授权。",
            )
        elif preference_mismatch:
            recommendation, reason = (
                "verify_first",
                "岗位与你已填写的求职意向存在差异，先确认是否接受，再决定准备与投递。",
            )
        elif missing and (len(missing) >= 2 or not supporting):
            recommendation, reason = (
                "prepare_first",
                f"已识别资格条件未见冲突，档案尚缺{len(missing)}项技能证据；先核对并补充真实经历。",
            )
        else:
            recommendation, reason = (
                "apply_now",
                "已识别资格条件符合，现有证据支持优先查看并准备投递；仍需核对官网完整要求。",
            )
        board.append(
            JobDecision(
                job_id=source.job_id,
                snapshot_id=source.snapshot_id,
                priority=1,
                recommendation=recommendation,
                rationale=reason,
                recruitment_category=fields.get("employment_type"),
                degree=fields.get("degree_requirement"),
                graduation_year=fields.get("graduation_year"),
                salary=salary,
                deadline_at=fields.get("deadline_at"),
                mentioned_skills=skill_names,
                supported_skills=supporting,
                missing_evidence=missing,
                requirement_notes=requirement_notes,
                blockers=blockers,
                questions=list(dict.fromkeys(questions))[:5],
                evidence_ids=[e.id for e in body.evidence if e.job_id == source.job_id][:6],
            )
        )
    order = {
        "apply_now": 0,
        "prepare_first": 1,
        "verify_first": 2,
        "compare_only": 3,
        "deprioritize": 4,
    }
    board.sort(
        key=lambda j: (order[j.recommendation], len(j.missing_evidence), -len(j.supported_skills))
    )
    for index, row in enumerate(board, 1):
        row.priority = index
    priorities = []
    for skill in body.skills:
        ids = list(dict.fromkeys(citations[e].job_id for e in skill.evidence_ids))
        count = (
            sum(
                any(row.job_id == j and skill.skill in row.missing_evidence for row in board)
                for j in ids
                if j in matches and matches[j].eligibility != "ineligible"
            )
            if used and profile.skills_in_matching
            else None
        )
        priorities.append(
            SkillPriority(
                skill=skill.skill,
                job_count=skill.job_count,
                missing_evidence_count=count,
                job_ids=ids,
                evidence_ids=skill.evidence_ids,
            )
        )
    priorities.sort(key=lambda s: (-(s.missing_evidence_count or 0), -s.job_count, s.skill))
    actions = []

    def action(
        category, title, when, task, deliverable, done_when, ids, evidence_ids, priority="P1"
    ):
        if not evidence_ids:
            return
        actions.append(
            PreparationAction(
                priority=priority,
                category=category,
                title=title,
                when=when,
                task=task,
                deliverable=deliverable,
                done_when=done_when,
                job_ids=list(dict.fromkeys(ids)),
                evidence_ids=list(dict.fromkeys(evidence_ids))[:12],
            )
        )

    uncertain = [r for r in board if r.recommendation in {"verify_first", "deprioritize"}]
    if uncertain or not used:
        targets = uncertain[:3] or board[:3]
        action(
            "verify",
            "先核实影响投递的硬条件",
            "今天",
            "逐项核对学历、毕业时间、招聘类别与到岗要求；未写明的条件向招聘方确认，不把未知当作符合。",
            "一份逐岗位的已确认/待确认条件清单",
            "每项条件都有原文依据、招聘方答复或明确待确认标记",
            [r.job_id for r in targets],
            [e for r in targets for e in r.evidence_ids],
            "P0",
        )
    gaps = [s for s in priorities if s.missing_evidence_count] if used else priorities[:3]
    if used and gaps:
        top = gaps[:2]
        names = "、".join(s.skill for s in top)
        action(
            "resume_evidence",
            f"核对并补充{names}的真实证据",
            "今天至第2天",
            "先确认是否已有相关经历。若有，补充你负责的任务、方案、验证结果和可核对材料；若无，明确标记未实践，再安排练习。不要编造项目或量化数据。",
            "真实项目经历条目，或明确列出的待实践项",
            "能说明自己的贡献，并能提供代码、测试、演示或其他可验证材料",
            [j for s in top for j in s.job_ids],
            [e for s in top for e in s.evidence_ids],
        )
    for skill in gaps[:2]:
        task, output = SKILL_PRACTICE.get(
            skill.skill,
            (
                f"对照所引岗位要求，用{skill.skill}复现一项相关功能",
                "代码、运行命令、测试结果、失败案例和方案取舍",
            ),
        )
        action(
            "practice",
            f"{skill.skill}：形成一份可展示的工程产出",
            "第2至第5天（按实际基础调整）",
            task + "。已有合格作品可直接整理证据，无需重复练习。",
            output,
            "能够现场运行、解释方案，并复现至少一条失败或边界路径",
            skill.job_ids,
            skill.evidence_ids,
        )
    eligible = [r for r in board if r.recommendation == "apply_now"]
    if eligible:
        action(
            "apply",
            "为优先岗位准备投递材料",
            "今天起，先核对招聘截止时间",
            "逐个阅读完整JD，将真实相关经历与岗位要求对应；准备一段项目介绍，再从官方入口投递并自行记录进度。",
            "岗位—经历对照表、针对该岗位的简历与项目介绍",
            "已核实硬条件，材料中的每项能力都有真实支撑",
            [r.job_id for r in eligible[:3]],
            [e for r in eligible[:3] for e in r.evidence_ids],
            "P0",
        )
    labels = Counter(r.recommendation for r in board)
    if used:
        summary = (
            f"本次{len(board)}个样本中，{labels['apply_now']}个可优先查看投递，"
            f"{labels['prepare_first']}个建议先补充证据，{labels['verify_first']}个需先核实，"
            f"{labels['deprioritize']}个暂缓。排序是准备优先级，不是录用概率。"
        )
    else:
        summary = (
            f"已对比{len(board)}个岗位的条件与技能要求。未使用有效个人档案，"
            "本报告提供岗位差异与准备线索，不给出个人适配或录用结论。"
        )
    return CareerDecision(
        focus=request.requested_output,
        profile_used=used,
        summary=summary,
        jobs=board,
        skill_priorities=priorities[:8],
        actions=sorted(actions, key=lambda a: a.priority)[:6],
    )


def validate_decision(body: ReportBody) -> None:
    decision = body.decision
    if decision is None:
        return
    sources = {(s.job_id, s.snapshot_id) for s in body.sources}
    evidence = {e.id: e for e in body.evidence}
    if {(r.job_id, r.snapshot_id) for r in decision.jobs} != sources or len(decision.jobs) != len(
        sources
    ):
        raise ResearchFailure("RESEARCH_DECISION_INVALID")
    for row in decision.jobs:
        if any(
            e not in evidence
            or evidence[e].job_id != row.job_id
            or evidence[e].snapshot_id != row.snapshot_id
            for e in row.evidence_ids
        ):
            raise ResearchFailure("RESEARCH_DECISION_INVALID")
        if not decision.profile_used and (
            row.recommendation not in {"compare_only", "deprioritize"}
            or row.supported_skills
            or row.missing_evidence
        ):
            raise ResearchFailure("RESEARCH_DECISION_INVALID")
    job_ids = {s.job_id for s in body.sources}
    for row in [*decision.actions, *decision.skill_priorities]:
        if (
            not row.job_ids
            or not set(row.job_ids) <= job_ids
            or not row.evidence_ids
            or not set(row.evidence_ids) <= evidence.keys()
        ):
            raise ResearchFailure("RESEARCH_DECISION_INVALID")
        if any(evidence[e].job_id not in row.job_ids for e in row.evidence_ids):
            raise ResearchFailure("RESEARCH_DECISION_INVALID")
    if decision.narrative:
        validate_narrative(body, decision.narrative)


def validate_narrative(
    body: ReportBody, narrative: ResearchNarrative, allowed_ids: set[UUID] | None = None
) -> None:
    known = allowed_ids if allowed_ids is not None else {e.id for e in body.evidence}
    if any(
        not set(note.evidence_ids) <= known for note in [narrative.answer, *narrative.tradeoffs]
    ):
        raise ResearchFailure("RESEARCH_SYNTHESIS_CITATION_INVALID")


def synthesis_context(body: ReportBody, question: str) -> str:
    # No profile fields, matching conditions, resume excerpts or private skill proofs.
    selected = []
    budget = 0
    for source in body.sources:
        rows = sorted(
            (e for e in body.evidence if e.job_id == source.job_id),
            key=lambda e: {"responsibilities": 0, "requirements": 1, "skills": 2}.get(e.field, 3),
        )
        evidence = [{"id": str(e.id), "excerpt": e.excerpt[:420]} for e in rows][:3]
        row = {
            "company": source.company,
            "title": source.title,
            "location": source.location,
            "status": source.verification_status,
            "evidence": evidence,
        }
        size = len(json.dumps(row, ensure_ascii=False).encode())
        if budget + size > 8500:
            break
        selected.append(row)
        budget += size
    question = re.sub(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}", "[邮箱已省略]", question)
    question = re.sub(r"(?<!\d)1[3-9]\d{9}(?!\d)", "[电话已省略]", question)
    sent_ids = {e["id"] for job in selected for e in job["evidence"]}
    team_findings = [
        {"summary": note.summary[:500], "evidence_ids": note.evidence_ids}
        for note in body.agent_collaboration.messages
        if body.agent_collaboration.mode == "autonomous"
        and note.recipient == "supervisor"
        and note.evidence_ids
        and set(note.evidence_ids) <= sent_ids
    ][:4]
    return json.dumps(
        {
            "question": question[:1600],
            "jobs": selected,
            "team_findings": team_findings,
            "scope_note": "仅为所选JD样本；未提供个人档案，不得断言用户具备或缺少某项能力",
        },
        ensure_ascii=False,
    )
