import asyncio
import json
from collections.abc import Awaitable, Callable
from typing import Any, TypedDict
from uuid import UUID

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.graph import END, START, StateGraph
from langsmith import tracing_context
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.agent_engine import research_tools as tools
from app.agent_engine.research_plan import PLAN_SYSTEM, ResearchPlan, local_plan, validate_plan
from app.agent_engine.research_synthesis import SYNTHESIS_SYSTEM
from app.api.research_contracts import ReportBody, ResearchNarrative
from app.core.config import Settings
from app.core.telemetry import tracer
from app.domain.research import ModelFailure, ResearchFailure, ResearchStage
from app.integrations.llm_gateway import ModelGateway
from app.repositories import accounts
from app.services import research
from app.services import research_materials as materials
from app.services.research_decision import build_decision, synthesis_context, validate_narrative

type Database = Callable[..., Awaitable[Any]]


class State(TypedDict):
    round: int
    followup: bool
    ready: bool


class Planned(BaseModel):
    plan: ResearchPlan
    model_id: str | None = None
    limitation: str | None = None


class ResearchFlow:
    def __init__(
        self,
        settings: Settings,
        claim: research.Claim,
        context: tools.ExecutionContext,
        database: Database,
        gateway: ModelGateway,
    ) -> None:
        self.settings = settings
        self.claim = claim
        self.context = context
        self.request = context.request
        self.db = database
        self.gateway = gateway

    async def journal[T: BaseModel](
        self,
        task_id: str,
        stage: ResearchStage,
        schema: type[T],
        action: Callable[[], Awaitable[T]],
        start: str,
        summary: Callable[[T], tuple[str, int | None]],
    ) -> T:
        with tracer.start_as_current_span(
            "research.task",
            attributes={"careeragent.task_id": task_id},
            record_exception=False,
            set_status_on_exception=False,
        ):
            existing = await self.db(
                research.workflow_task, self.claim, task_id, stage, message=start
            )
            if existing is not None:
                return schema.model_validate(existing)
            result = await action()
            message, count = summary(result)
            await self.db(
                research.workflow_task,
                self.claim,
                task_id,
                stage,
                result=result.model_dump(mode="json"),
                message=message,
                count=count,
            )
            return result

    async def load[T: BaseModel](self, task_id: str, schema: type[T]) -> T:
        return schema.model_validate(await self.db(research.task_result, self.claim, task_id))

    async def prepare(self, _state: State) -> dict:
        def assemble(db: Session) -> materials.SearchScope:
            with db.begin():
                return materials.context(db, self.context.owner, self.request)

        await self.journal(
            "context",
            "context",
            materials.SearchScope,
            lambda: self.db(assemble),
            "确认授权范围与样本条件。",
            lambda value: (
                "已确认本次可用数据范围。",
                len(self.request.job_ids) or len(value.companies),
            ),
        )
        return {}

    async def plan(self, _state: State) -> dict:
        async def choose() -> Planned:
            configured = bool(self.settings.llm_api_base_url and self.settings.llm_model_id)
            note = None
            if self.request.allow_external_model and configured:
                try:
                    plan = await self.gateway.structured_output(
                        self.claim,
                        "planner",
                        "plan",
                        system=PLAN_SYSTEM,
                        context=json.dumps(
                            {
                                "question": self.request.question,
                                "include_profile": self.request.include_profile,
                                "requested_output": self.request.requested_output,
                            },
                            ensure_ascii=False,
                        ),
                        output=ResearchPlan,
                        max_output_tokens=700,
                    )
                    validate_plan(plan, self.request.include_profile, 3)
                    return Planned(plan=plan, model_id=self.settings.llm_model_id)
                except ModelFailure as exc:
                    if exc.code == "MODEL_BUDGET_EXCEEDED":
                        raise
                    note = (
                        "模型响应超时，已采用本地计划。"
                        if exc.code == "MODEL_TIMEOUT"
                        else "模型计划未通过校验，已采用本地计划。"
                    )
            elif self.request.allow_external_model:
                note = "当前环境未配置模型，已采用本地计划。"
            plan = local_plan(self.request.include_profile)
            validate_plan(plan, self.request.include_profile, 3)
            return Planned(plan=plan, limitation=note)

        await self.journal(
            "planner",
            "plan",
            Planned,
            choose,
            "拆解任务并检查依赖。",
            lambda result: (
                result.limitation or "已校验计划依赖、工具与执行范围。",
                len(result.plan.tasks),
            ),
        )
        return {}

    async def orchestrate(self, state: State) -> dict:
        round_id = state["round"]
        scope = await self.load("context", materials.SearchScope)
        plan = (await self.load("planner", Planned)).plan
        validate_plan(plan, self.request.include_profile, 3)
        pending = list(plan.tasks)
        completed: dict[str, BaseModel] = {}
        discovery_id = next(task.task_id for task in pending if task.kind == "discovery")

        async def run_task(task) -> tuple[str, BaseModel]:
            task_id = f"{task.kind}_{round_id}"
            if task.kind == "discovery":
                result = await self.journal(
                    task_id,
                    "discovery",
                    tools.PinnedJobs,
                    lambda: self.invoke(
                        "job_search",
                        task.tool_allowlist,
                        tools.SearchArguments(scope=scope, index=round_id),
                    ),
                    "按授权范围检索岗位并锁定快照。",
                    lambda data: ("已保存本轮岗位快照索引。", len(data.refs)),
                )
            else:
                target = tools.PinnedJobs.model_validate(completed[discovery_id].model_dump())
                if task.kind == "matching":
                    result = await self.journal(
                        task_id,
                        "analysis",
                        tools.MatchOutput,
                        lambda: self.invoke("match_jobs", task.tool_allowlist, target),
                        "对照已授权档案与岗位要求。",
                        lambda data: ("已汇总个人资格与技能差距。", len(data.matches)),
                    )
                else:
                    result = await self.journal(
                        task_id,
                        "analysis",
                        materials.EvidenceAnalysis,
                        lambda: self.invoke("job_evidence_stats", task.tool_allowlist, target),
                        "提取原文证据并统计技能提及。",
                        lambda data: ("已整理技能和岗位条件证据。", len(data.evidence)),
                    )
            return task.task_id, result

        while pending:
            ready = [task for task in pending if set(task.depends_on) <= completed.keys()]
            batch = ready[: self.settings.research_task_parallelism]
            if not batch:
                raise ResearchFailure("INVALID_PLAN_DEPENDENCY")
            results = await asyncio.gather(
                *(run_task(task) for task in batch), return_exceptions=True
            )
            for result in results:
                if isinstance(result, BaseException):
                    raise result
                name, content = result
                completed[name] = content
            pending = [task for task in pending if task.task_id not in completed]
        return {"followup": False}

    async def invoke(self, name: str, allowed: list[str], data: BaseModel) -> Any:
        return await tools.invoke(name, allowed, data, self.context, self.settings, self.db)

    async def evidence(self, round_id: int):
        refs = (await self.load(f"discovery_{round_id}", tools.PinnedJobs)).refs
        analysis = await self.load(f"analysis_{round_id}", materials.EvidenceAnalysis)
        return refs, analysis

    async def observe(self, state: State) -> dict:
        index = state["round"]
        scope = await self.load("context", materials.SearchScope)
        refs, analysis = await self.evidence(index)

        class Observation(BaseModel):
            followup: bool
            warnings: list[str]

        def verify(db: Session) -> Observation:
            with db.begin():
                allowed = materials.sources(db, self.context.owner, self.request.scope, refs)
                if len(allowed) != len(refs):
                    raise ResearchFailure("RESEARCH_SOURCE_UNAVAILABLE")
                followup = False
                warnings = []
                if not analysis.findings:
                    if index < min(self.settings.research_max_replans, len(scope.keywords) - 1):
                        followup = True
                        warnings.append(
                            f"当前关键词证据不足，保持原范围并补查「{scope.keywords[index + 1]}」。"
                        )
                    else:
                        warnings.append("本次范围内未找到可引用的岗位原文。")
                uncertain = sum(item.verification_status != "open_confirmed" for item in allowed)
                if uncertain:
                    warnings.append(f"有 {uncertain} 条样本没有近期开放核验，投递前请核对官网。")
                if len(allowed) >= self.settings.research_max_sample:
                    warnings.append("已达单次样本上限，统计仅覆盖本次纳入的岗位。")
                found_companies = [item.company.casefold() for item in allowed if item.company]
                missing = [
                    name
                    for name in scope.companies
                    if not any(
                        alias.casefold() in company
                        for alias in materials.employer_aliases(name)
                        for company in found_companies
                    )
                ]
                if missing:
                    warnings.append(f"样本未覆盖：{'、'.join(missing)}。")
                return Observation(followup=followup, warnings=warnings)

        result = await self.journal(
            f"observer_{index}",
            "observer",
            Observation,
            lambda: self.db(verify),
            "核查快照范围、招聘状态和证据缺口。",
            lambda note: (
                "发现证据缺口，将在原范围补查。" if note.followup else "已核查引用范围与证据。",
                len(note.warnings),
            ),
        )
        if not result.followup and not analysis.findings:
            raise ResearchFailure("RESEARCH_NO_EVIDENCE")
        return {"followup": result.followup, "round": index + 1 if result.followup else index}

    async def synthesize(self, state: State) -> dict:
        index = state["round"]
        scope = await self.load("context", materials.SearchScope)
        refs, analysis = await self.evidence(index)
        plan = await self.load("planner", Planned)
        match = (
            await self.load(f"matching_{index}", tools.MatchOutput)
            if self.request.include_profile
            else tools.MatchOutput(profile_version=None, matches=[])
        )
        observed = await self.db(research.task_result, self.claim, f"observer_{index}")

        def assemble(db: Session) -> ReportBody:
            with db.begin():
                limits = ["统计反映本次 JD 样本中的技术提及。"] + observed["warnings"]
                if plan.limitation:
                    limits.append(plan.limitation)
                if index:
                    limits.append(f"完成 {index} 次限定范围补查。")
                if self.request.include_profile and match.profile_version is None:
                    limits.append("本次暂无可用于匹配的个人档案。")
                result = ReportBody(
                    requested_companies=scope.companies,
                    keyword=scope.keywords[index],
                    city=self.request.city,
                    scope=self.request.scope,
                    sample_limit=self.settings.research_max_sample,
                    sources=materials.sources(db, self.context.owner, self.request.scope, refs),
                    evidence=analysis.evidence,
                    findings=analysis.findings,
                    skills=analysis.skills,
                    matches=match.matches,
                    limitations=limits,
                    profile_version=match.profile_version,
                )
                pinned = materials.permitted_snapshots(
                    db, self.context.owner, self.request.scope, refs
                )
                profile = (
                    accounts.get_profile(db, self.context.owner)
                    if self.request.include_profile
                    else None
                )
                result.decision = build_decision(
                    result, self.request, {s.id: s for _, s in pinned}, profile
                )
                materials.validate_report(db, self.context.owner, result)
                return result

        async def produce() -> ReportBody:
            result = await self.db(assemble)
            assert result.decision is not None
            if self.request.allow_external_model and self.request.allow_model_synthesis:
                if self.settings.llm_api_base_url and self.settings.llm_model_id:
                    context = synthesis_context(result, self.request.question)
                    sampled = len(json.loads(context)["jobs"])
                    if sampled < len(result.sources):
                        result.limitations.append(
                            f"受上下文预算限制，AI综合分析使用其中{sampled}个岗位的证据摘录；"
                            "本地条件对照仍覆盖全部纳入岗位。"
                        )
                    try:
                        narrative = await self.gateway.structured_output(
                            self.claim,
                            "synthesis",
                            "decision",
                            system=SYNTHESIS_SYSTEM,
                            context=context,
                            output=ResearchNarrative,
                            max_output_tokens=1600,
                            timeout_seconds=self.settings.research_synthesis_timeout_seconds,
                        )
                        allowed = {
                            UUID(e["id"])
                            for j in json.loads(context)["jobs"]
                            for e in j["evidence"]
                        }
                        validate_narrative(result, narrative, allowed)
                        result.decision.narrative = narrative
                        result.decision.synthesis_mode = "model"
                    except (ModelFailure, ResearchFailure):
                        result.decision.synthesis_mode = "fallback"
                        result.limitations.append(
                            "AI综合分析暂不可用或未通过引用校验，已保留基于岗位证据与档案规则生成的决策清单。"
                        )
                else:
                    result.decision.synthesis_mode = "fallback"
                    result.limitations.append(
                        "当前环境未配置模型，报告使用本地岗位对照与准备规则。"
                    )
            return result

        await self.journal(
            "report",
            "report",
            ReportBody,
            produce,
            "形成投递建议、证据缺口与准备清单。",
            lambda report: ("已生成求职决策报告并检查引用。", len(report.sources)),
        )
        return {"ready": True}


async def execute(
    settings: Settings,
    claim: research.Claim,
    checkpointer: AsyncPostgresSaver,
    database: Database,
    gateway: ModelGateway,
) -> tuple[ReportBody, str | None]:
    owner, request = await database(research.execution_input, claim)
    context = tools.ExecutionContext(owner, claim, request, settings.research_max_sample)
    flow = ResearchFlow(settings, claim, context, database, gateway)
    builder = StateGraph(State)
    builder.add_node("context", flow.prepare)
    builder.add_node("plan", flow.plan)
    builder.add_node("orchestrate", flow.orchestrate)
    builder.add_node("observer", flow.observe)
    builder.add_node("report", flow.synthesize)
    builder.add_edge(START, "context").add_edge("context", "plan").add_edge("plan", "orchestrate")
    builder.add_edge("orchestrate", "observer")
    builder.add_conditional_edges(
        "observer",
        lambda state: "orchestrate" if state["followup"] else "report",
        {"orchestrate": "orchestrate", "report": "report"},
    )
    builder.add_edge("report", END)
    graph = builder.compile(checkpointer=checkpointer)
    config: RunnableConfig = {
        "configurable": {"thread_id": str(claim.run_id)},
        "recursion_limit": 24,
    }
    with tracing_context(enabled=False):
        saved = await graph.aget_state(config)
        if not saved.values.get("ready") or saved.next:
            initial = (
                None
                if saved.created_at is not None
                else State(round=0, followup=False, ready=False)
            )
            await graph.ainvoke(initial, config, durability="sync")
    report = await flow.load("report", ReportBody)
    model_id = (
        settings.llm_model_id
        if report.decision and report.decision.synthesis_mode == "model"
        else (await flow.load("planner", Planned)).model_id
    )
    return report, model_id
