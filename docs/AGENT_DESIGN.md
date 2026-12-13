# CareerAgent · Agent 系统详细设计

2026-12-11 规范增补：[自主团队设计](superpowers/specs/2026-12-11-autonomous-agents-mcp-recommendation-design.md)覆盖本次 FR-08/09/18/23 的增强执行路径，既有本地流程保留兼容。`allow_external_model` 仍只授权规划；另有 `allow_agent_reasoning` 才允许专业 Agent 读取本次岗位证据并调用外部模型。各角色独立原生工具循环，Supervisor 动态分配有界任务，团队消息只存结论摘要和真实引用。个人匹配工具结果不回传模型。`allow_web_access` 独立控制 MCP Search/Fetch；网页为不可信输入，不得改变权限和预算。默认团队最多 4 轮、每次专业 Agent 最多 3 步，继续受全局运行/工具/费用限制。已记录但无可恢复响应的模型调用不自动重发计费，回退本地并记录限制。

> **Agent Design Specification**  
> 状态：实施规范｜更新：2026-10-29  
> 规范路径：`docs/AGENT_DESIGN.md`  
> 上游规范：[`PRD.md`](./PRD.md) · [`ARCHITECTURE.md`](./ARCHITECTURE.md) · [`DATA_SCHEMA.md`](./DATA_SCHEMA.md)  
> 适用范围：FR-07～FR-14、FR-18；关联 AT-07～AT-11、AT-15～AT-16

## 0. 目标与规范边界

CareerAgent 的 Agent 系统承担**复杂求职研究、证据驱动的综合分析、学习计划生成与知识辅导**。岗位管理、认证授权、订阅推送、进度持久化和确定性资格判断由领域服务负责。

- **编排运行时**：LangGraph；研究任务由独立 `research` Worker 执行，API 只负责创建、查询、取消与事件订阅。
- **业务数据权威源**：PostgreSQL 中的 `research_runs`、`research_tasks`、`run_events`、`research_reports` 及证据表。
- **Graph 状态**：使用 `AsyncPostgresSaver`，`thread_id = run_id`；Checkpoint 是图恢复机制，不替代业务 Run 状态机或审计记录。
- **工具入口**：Tool Registry + 领域服务；Agent 不直接访问数据库连接、ORM Session、密钥或任意网络地址。
- **传输协议**：HTTP REST + Server-Sent Events（SSE）；事件必须先持久化、再推送或回放。
- **结构化输出**：LLM 输出必须经过 Pydantic v2 约束、领域校验和来源验证。
- **权限**：通过 Worker 从数据库加载可信 `ExecutionContext`；模型生成的用户标识和权限声明不参与授权判断。

## 1. 任务分类与路由

| 用户请求 | 执行路径 | 执行单元 | 输出 |
|---|---|---|---|
| 搜索、筛选、收藏职位 | `DIRECT_SERVICE` | Job/Matching/Application Service | 同步业务 DTO |
| 解释一条 JD、基础职位问答 | `SIMPLE_RAG` | 检索 + 受控 LLM 调用 | 带来源的解释 |
| 跨企业对比、研究收藏岗位、综合求职策略 | `DEEP_RESEARCH` | Research Graph | 研究报告与引用 |
| 从目标职位生成学习计划 | `LEARNING_PLAN` | LearningPlanner + 异步任务 | 结构化学习计划 |
| 对某技能提问和追问 | `LEARNING_TUTOR` | Learning Agent + 资源检索 | 多轮讲解与引用 |
| 更新收藏、进度、投递状态 | `DIRECT_SERVICE` | 领域服务 | 状态变更结果 |

**路由策略**：服务端先基于 API 入口和请求意图做确定性路由；仅对自然语言请求采用受约束的 Intent Router（规则优先、结构化 LLM 兜底）。`DEEP_RESEARCH` 必须得到持久化 `run_id`，不得在 HTTP 请求进程中直接执行长任务。

## 2. Research Graph：整体工作流

```mermaid
flowchart TD
    API["Research API：创建 run_id"] --> Q["Outbox → Redis / arq"]
    Q --> LOAD["Worker：加载权限与持久任务状态"]
    LOAD --> CTX["ContextAssembler"]
    CTX --> PLAN["Planner：生成研究 DAG"]
    PLAN --> VALID{"PlanValidator"}
    VALID -->|可修复且有重试额度| PLAN
    VALID -->|无效且额度耗尽| FAIL["可解释失败终态"]
    VALID -->|有效| ORCH["Orchestrator：就绪任务调度"]
    ORCH --> W["Discovery / Analysis / Matching"]
    W --> OBS["Observer：事实与证据校验"]
    OBS --> CHECK{"存在需补查缺口且预算允许？"}
    CHECK -->|是| REPLAN["有限重规划"]
    REPLAN --> VALID
    CHECK -->|否| SYN["Synthesis：结构化结论"]
    SYN --> VERIFY["FinalValidator：引用与 Schema 校验"]
    VERIFY --> FINAL["事务保存报告与 Run 终态"]
    FAIL --> EVENT["Run Events / SSE 回放"]
    FINAL --> EVENT
```

**执行约定**：一个 Research Run 对应一个顶层 Worker Job 和一个 LangGraph Thread。Orchestrator 在 Graph 运行进程内部使用有界 `asyncio` 并发执行就绪子任务；不再将每个子节点重复投递到 Redis。Worker 重试必须先检查 `research_runs` 终态、租约、Checkpoint 和任务结果，避免双重执行。

### 2.1 节点与实现类型

| 节点 | 实现类型 | 输入 | 输出/副作用 |
|---|---|---|---|
| `context_assembler` | 确定性 Service | 授权用户、问题、目标职位 | 受限引用、个人档案摘要、上下文预算 |
| `planner` | LLM Structured Output | 目标、上下文、已知来源、预算 | `ResearchPlan` |
| `plan_validator` | 确定性 | `ResearchPlan`、Tool Registry | 拓扑顺序、合法性错误、可执行计划 |
| `orchestrator` | 确定性异步节点 | DAG、已完成任务和预算 | 任务结果、工具事件、状态更新 |
| `discovery_worker` | LLM + 受控工具 | 岗位研究范围 | 候选职位、来源引用、未知项 |
| `analysis_worker` | SQL/统计 + LLM 综合 | JD 快照与分析目标 | 技能/资格/差异分析 |
| `matching_worker` | MatchingService + LLM 解释 | 用户授权简历与岗位 IDs | 三态资格、可解释匹配及差距 |
| `observer` | 规则 + 可选 LLM Judge | Claims、任务输出、证据 | `ObservationResult` |
| `synthesis` | LLM Structured Output | 已通过验证的结果 | `ResearchReportDraft` |
| `final_validator` | 确定性 | 草稿与 Evidence Store | 引用校验结果、发布/降级决定 |
| `finalize` | 事务性 Service | 经验证报告、状态和用量 | `research_reports`、终态事件、额度结算 |

`discovery`、`analysis`、`matching` 是**任务类型**，并非强制要求每个任务调用独立 LLM。固定规则、聚合 SQL 与可复用领域逻辑应优先在服务端执行。

## 3. 核心类型契约

以下字段是实现边界，允许增补非破坏性字段；禁止修改字段语义。所有 DTO 的外部序列化均采用 `snake_case`。

### 3.1 研究请求与可信执行上下文

```python
from datetime import datetime
from typing import Literal
from uuid import UUID
from pydantic import BaseModel, ConfigDict, Field

class ResearchRunCreate(BaseModel):
    question: str = Field(min_length=5, max_length=4000)
    job_ids: list[UUID] = Field(default_factory=list, max_length=100)
    include_profile: bool = False
    requested_output: Literal["career_report", "job_comparison", "skill_gap"] = "career_report"

class ExecutionContext(BaseModel):
    model_config = ConfigDict(frozen=True)
    run_id: UUID
    owner_user_id: UUID             # 从认证与数据库获取，不由 LLM 指定
    allowed_job_ids: tuple[UUID, ...]
    consented_profile: bool
    allowed_tool_names: tuple[str, ...]
    deadline_at: datetime
    quota_reservation_id: UUID | None = None
    trace_id: str
```

API 必须验证 `job_ids` 的访问权限；`ExecutionContext` 是运行时私有对象，不写入 Prompt，不由 Graph State 的输入字段恢复权限。

### 3.2 Planner DAG

```python
from pydantic import BaseModel, Field, model_validator
from typing import Literal

TaskKind = Literal["discovery", "analysis", "matching"]

class PlanTask(BaseModel):
    task_id: str = Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")
    kind: TaskKind
    objective: str = Field(min_length=5, max_length=800)
    depends_on: list[str] = Field(default_factory=list)
    tool_allowlist: list[str] = Field(default_factory=list)
    expected_output: str = Field(max_length=400)

class ResearchPlan(BaseModel):
    version: int = Field(ge=1)
    objective: str = Field(min_length=5, max_length=1200)
    tasks: list[PlanTask] = Field(min_length=1, max_length=12)
    success_criteria: list[str] = Field(min_length=1, max_length=12)
```

`PlanValidator` 在 Pydantic 校验之后，还要完成以下**跨字段校验**：任务 ID 唯一、所有依赖存在、不允许自依赖或 DAG 环、任务工具为该类型的可授权工具、任务数与预计预算受限。可通过拓扑排序实现；无效计划只允许有限次数纠正。`model_validator` 可用于局部字段规则，DAG 约束由服务端统一校验。

### 3.3 Graph State

```python
from typing import Any, TypedDict

class ResearchState(TypedDict, total=False):
    run_id: str
    question: str
    requested_output: str
    job_ids: list[str]
    plan: dict[str, Any]              # 由 ResearchPlan 校验后序列化
    plan_version: int
    task_result_refs: dict[str, str]   # task_id → 持久化结果引用
    evidence_ids: list[str]           # 去重后使用，不由并行节点直接追加
    observation_ref: str | None
    report_draft_ref: str | None
    replan_count: int
    next_action: str
    error_code: str | None
```

**State 原则**：仅保留可序列化的小型状态和对象引用，不保存完整简历、密钥、HTTP Client、ORM Session、海量网页正文或原始 Tool Trace。并行任务的结果由 Orchestrator 单节点聚合并一次性更新 `task_result_refs`；如果改用 LangGraph `Send` 并发 fan-out，必须显式定义 reducer 与冲突合并语义，不能依赖同一字段的并发覆盖。

### 3.4 任务结果和引用

```python
class EvidenceRef(BaseModel):
    evidence_id: UUID
    snapshot_id: UUID
    source_url: str
    verified_at: datetime | None = None

class TaskResult(BaseModel):
    task_id: str
    status: Literal["succeeded", "failed", "skipped"]
    summary: str = Field(max_length=6000)
    evidence_ids: list[UUID] = Field(default_factory=list)
    finding_refs: list[str] = Field(default_factory=list)
    unknowns: list[str] = Field(default_factory=list)
    error_code: str | None = None

class Claim(BaseModel):
    claim_id: str
    text: str
    kind: Literal["source_fact", "derived_inference", "learning_recommendation"]
    evidence_ids: list[UUID] = Field(default_factory=list)
    uncertainty: str | None = None
```

`EvidenceRef` 由可信 `EvidenceResolver` 查库生成；Tool、LLM 只返回已知 ID，不能凭空构造来源 URL。生成报告后必须检查每个 `source_fact` 是否有可访问的关联证据。

### 3.5 Observer 与最终报告

```python
class ObservationIssue(BaseModel):
    code: Literal[
        "MISSING_EVIDENCE", "STALE_SOURCE", "UNVERIFIED_JOB_STATUS",
        "CONFLICTING_FACTS", "PROFILE_SCOPE_VIOLATION",
        "UNSUPPORTED_CLAIM", "TASK_COVERAGE_GAP", "SKILL_PROVENANCE_ERROR"
    ]
    severity: Literal["info", "warning", "blocking"]
    affected_claim_ids: list[str] = Field(default_factory=list)
    affected_task_ids: list[str] = Field(default_factory=list)
    detail: str
    remediation: str | None = None

class ObservationResult(BaseModel):
    issues: list[ObservationIssue] = Field(default_factory=list)
    missing_objectives: list[str] = Field(default_factory=list)
    suggested_followup_tasks: list[PlanTask] = Field(default_factory=list)
    can_publish_with_caveats: bool = True

class ResearchReportDraft(BaseModel):
    title: str
    summary: str
    findings: list[Claim]
    recommended_job_ids: list[UUID] = Field(default_factory=list)
    skill_gap_ids: list[UUID] = Field(default_factory=list)
    next_actions: list[str] = Field(default_factory=list)
    unknowns: list[str] = Field(default_factory=list)
```

最终 `ResearchReport` 的 `generated_at`、模型版本、来源快照范围和归属信息由服务端填写，不由模型输出作为可信元数据。

## 4. 调度、状态机与执行预算

### 4.1 Research Run 状态机

```mermaid
stateDiagram-v2
    [*] --> queued
    queued --> running
    queued --> cancelled
    running --> succeeded
    running --> failed
    running --> cancelled
    running --> budget_exceeded
    running --> awaiting_input
    running --> recovery_pending
    awaiting_input --> queued
    awaiting_input --> cancelled
    recovery_pending --> queued
    recovery_pending --> failed
    succeeded --> [*]
    failed --> [*]
    cancelled --> [*]
    budget_exceeded --> [*]
```

- `queued`：已入库并创建 Outbox，等待可靠投递。
- `running`：Worker 获取租约并写入心跳；定期核查 `cancel_requested_at`。
- `awaiting_input`：需要用户补充受控信息时暂停；P0 不引入外部副作用审批。
- `recovery_pending`：心跳失联后进入恢复扫描；根据 Checkpoint 和任务副作用记录决定重入。
- **终态不可逆**：`succeeded / failed / cancelled / budget_exceeded`。重新研究创建新的 `run_id`，可使用 `parent_run_id` 关联。

`research_tasks` 独立存储每个任务的 `pending / ready / running / succeeded / failed / skipped / cancelled` 状态与结果引用。任务依赖必须为成功或明确允许缺省，才可进入 `ready`。

### 4.2 配额和预算

| 参数 | 含义 | 约束位置 |
|---|---|---|
| `RESEARCH_MAX_STEPS` | 最大 Graph 调度/研究步骤 | Worker / Runtime |
| `RESEARCH_MAX_TOOL_CALLS` | 单 Run 工具调用上限 | Tool Registry |
| `RESEARCH_MAX_REPLANS` | 最多重新规划次数 | Planner / Orchestrator |
| `RESEARCH_TASK_PARALLELISM` | 并行子任务上限 | Orchestrator Semaphore |
| `RESEARCH_MAX_RUNTIME_SECONDS` | Run 执行时间预算 | Worker + Deadline |
| `RESEARCH_MAX_COST_USD` | 单 Run 估算成本上限 | Model Gateway / Quota Service |
| `RESEARCH_DAILY_LIMIT_PER_USER` | 用户每日研究额度 | Research Service |
| `GLOBAL_DAILY_COST_LIMIT_USD` | 全站当日模型成本预算 | Quota Service |

默认开发模板可设 `max_steps=24`、`max_replans=2`；其余参数通过配置提供，产品配额由运营后台调整。每次工具调用前检查取消标记、授权范围、调用次数与预算；用量需关联 `model_usage` 和 `research_runs`，失败/重试不得重复扣减已结算记录。

### 4.3 并发与恢复

1. Worker 以 Run 租约（`locked_by`、`lease_expires_at`）控制单 Run 独占执行。获取租约采用事务级条件更新；重复消息安全返回。
2. LangGraph 使用 `AsyncPostgresSaver`，`configurable.thread_id=str(run_id)`；Graph 版本写入 `research_runs.graph_version`。
3. Worker 失联后 Scheduler 标记 `recovery_pending`；校验现有 Checkpoint、任务幂等标记、Run 剩余预算，再恢复到 `queued`。
4. 对外部只读 Tool 可有限次数指数退避；具有副作用的工具由领域服务确保数据库唯一键或 `Idempotency-Key`。
5. Graph 升级后由版本兼容策略决定旧 Run 继续执行、迁移或安全失败；禁止盲目反序列化新版本无法理解的旧状态。
6. 用户取消不假定正在进行的外部网络请求立刻停止；在工具边界及节点间检查取消请求，并保证最终终态一致。

## 5. Tool Registry 与访问控制

### 5.1 工具契约

每个 Tool 至少具有：`name`、`version`、`description`、`input_model`、`output_model`、`risk_level`、`required_scopes`、`timeout_seconds`、`rate_limit_policy`、`idempotent`。

```python
class JobSearchInput(BaseModel):
    query: str = Field(min_length=1, max_length=500)
    city: str | None = None
    job_category: str | None = None
    graduation_year: int | None = None
    limit: int = Field(default=10, ge=1, le=50)

class JobSearchHit(BaseModel):
    job_id: UUID
    title: str
    company: str
    verification_status: str
    snapshot_id: UUID | None
    relevance_score: float | None

class JobSearchOutput(BaseModel):
    hits: list[JobSearchHit]
    coverage_note: str | None = None
```

可信工具调用形式：`invoke(tool_name, input_dto, execution_context)`；`execution_context` 由服务端注入且不可被 LLM 覆盖。所有查询通过共享的 `VisibilityPolicy` 强制 `public OR owner_user_id=current_user`，并检查用户对研究目标职位的访问权限。

### 5.2 P0 工具清单

| 工具名 | 读取/修改 | 服务依赖 | 安全边界 |
|---|---|---|---|
| `job_search` | 读取 | RetrievalService | 仅公开及本人私有岗位；硬筛选 |
| `job_get` | 读取 | JobService | 必须验证可见性；返回快照引用 |
| `job_compare` | 读取 | JobService / AnalyticsService | 仅研究中可访问的岗位集合 |
| `job_skill_stats` | 读取 | SkillTaxonomyService | 明确样本范围、数量和时间 |
| `evidence_resolve` | 读取 | EvidenceService | 来源 ID 及内容许可、私有访问控制 |
| `match_jobs` | 读取 | MatchingService | 仅当前用户的授权档案 |
| `profile_read_self` | 读取 | ProfileService | 默认剥离姓名、电话、邮箱等 PII |
| `skill_get` | 读取 | SkillService | 公共知识/授权技能 |
| `learning_resource_search` | 读取 | LearningResourceService | 仅已审核资源、返回真实链接 |
| `learning_plan_draft` | 无持久副作用 | LearningPlanner | 仅生成计划草稿，用户确认保存 |

**写入规则**：在 P0，研究 Agent 不直接执行 `application_submit`、`send_email`、`external_apply` 等外部操作；收藏与保存计划由 API 的用户明确操作触发。LLM 不允许生成任意 SQL 并交数据库执行。

### 5.3 外部内容处理

- 招聘 JD、网页、用户输入和学习资料进入模型前标记为**不可信外部内容**；模型执行指令仅来自受控 Prompt 与 Tool Registry。
- URL 导入经 SSRF 防护：协议、域名、DNS/IP、重定向链、响应大小与超时校验；不可连接内网、环回和云元数据地址。
- Tool Output 返回最小必需字段、长度限制和 `source_url/snapshot_id/evidence_id`；内容过长存储到证据对象并只在上下文保留引用。
- 对提示词注入、敏感信息请求和跨用户 ID 猜测必须由服务端拒绝，而非依赖模型拒答。

## 6. Context Engineering

ContextAssembler 从四类数据组装一次研究的最小上下文：

| 上下文 | 内容 | 持久位置 |
|---|---|---|
| Task Context | 问题、范围、完成任务摘要、待办与预算 | `ResearchState` + `research_tasks` |
| User Context | 已授权的技能、学历、方向、偏好、项目经历摘要 | `profiles` / `profile_skills` / `resumes` |
| Evidence Context | 相关岗位要求、来源引用、快照状态 | `job_evidence` / `job_snapshots` |
| Memory Context（P1） | 用户确认过的长期偏好 | 专用用户 Memory Store |

策略：领域检索 → 证据选择 → 去重/长度控制 → Token 预算 → Worker 子任务隔离 → 结果摘要与引用保留。上下文不能因压缩丢失 `evidence_id`。模型 Prompt 不包含完整未脱敏简历、Session Cookie 或系统密钥；用户未授权 AI 处理简历时，只能使用用户允许的结构化字段或请求用户授权。

## 7. Observer：事实与证据质量控制

| 规则 ID | 检查 | 处理 |
|---|---|---|
| OB-01 | `source_fact` 是否关联真实 `job_evidence` | 缺失标 `UNSUPPORTED_CLAIM`，阻止无证据事实发布 |
| OB-02 | evidence 是否属于当前授权的职位、有效快照 | 越界标 `PROFILE_SCOPE_VIOLATION` 或来源错误 |
| OB-03 | 是否将采集时间误当发布时间、旧快照当最新 | 标 `STALE_SOURCE`，附核验时间 |
| OB-04 | 状态是否将未知/失效嫌疑当已关闭或开放 | 标 `UNVERIFIED_JOB_STATUS` |
| OB-05 | 学历、届别、经验等条件是否与 JD 原文冲突 | 标 `CONFLICTING_FACTS` |
| OB-06 | 学习建议是否冒充 JD 明确要求 | 标 `SKILL_PROVENANCE_ERROR` |
| OB-07 | 研究问题的主要子目标是否覆盖 | 标 `TASK_COVERAGE_GAP` |
| OB-08 | 引用 URL/快照/证据的归属和可见性 | 阻止跨用户内容或伪造引用 |

Observer 优先运行确定性校验；对于跨文段矛盾等语义问题，调用受控 LLM Judge，并要求输出结构化问题列表。Observer 不自行修改原始 JD。`blocking` 问题必须移除不可信 Claim、请求补查或将结果转为明确的未知说明。

**重规划判定**：缺口具有可执行的补充查询、尚有允许来源和预算、`replan_count < max_replans` 时追加任务；否则带不确定性继续生成可发布部分。若任务目标无法以可信事实满足，则 Run 返回 `failed`，保留可用证据和原因。

## 8. Synthesis 与报告契约

- **报告结构**：标题、任务问题、数据范围、摘要、关键发现、推荐职位、技能差距、学习行动、已知限制、证据清单。
- **事实来源**：`source_fact` 仅允许关联已验证且可由当前用户查看的证据；`derived_inference` 必须说明分析依据；`learning_recommendation` 不作为官方要求。
- **数据版本**：报告记录 `profile_version`、所用职位 `snapshot_id[]`、`prompt_version`、`graph_version`、`model_id`、生成时间。
- **持久化**：报告保存和 Run `succeeded` 更新在同一数据库事务；终态事件必须在报告可读取后对客户端可见。
- **结果操作**：收藏岗位、建立订阅或保存学习计划，通过前端显式操作调用相应业务 API，避免报告生成直接触发外部副作用。

## 9. Learning Agent 与学习计划

### 9.1 Learning Plan Workflow

```mermaid
flowchart TD
    TARGET["一个或多个目标岗位"] --> REQ["JD Skills + Evidence"]
    REQ --> NORM["Skill Taxonomy / Aliases"]
    NORM --> GAP["Skill Gap Service + User Skill Evidence"]
    GAP --> DAG["Prerequisite DAG + Topological Sort"]
    DAG --> DRAFT["LearningPlanner：LLM 任务描述与学时建议"]
    DRAFT --> VALID["Plan Schema + Dependency Validator"]
    VALID --> CONFIRM["用户审阅/编辑/确认"]
    CONFIRM --> SAVE["LearningPlan / Items / Skill Progress"]
```

- 输入：目标 `job_ids`、`user_skill_progress`、用户自评和每周时间预算；只读取用户允许参与学习规划的档案。
- 硬约束：技能前置顺序、知识点存在性、目标关联、计划不能因重生成覆盖已完成的学习记录。
- LLM 负责生成用户友好的学习任务、解释和建议时长；规范技能 ID、先修依赖和保存操作由服务端控制。
- 输出包含 `skill_id`、`title`、`objectives`、`estimated_minutes`、`prerequisite_skill_ids`、`related_job_ids`、`resource_ids`。
- 计划重生成创建新版本或新计划快照，已确认的学习进度独立保留；修改计划使用 `version` 乐观锁。

### 9.2 Learning Tutor

Learning Tutor 采用按 `learning_session_id` 隔离的短会话，可使用 LangGraph 简单工具循环或受控 RAG Chain。它能够读取 `skill_get`、`learning_resource_search`、本人允许的学习记录，输出结构化引用与问题引导；无法确认资料时输出不确定性。会话消息存 `learning_messages`，不与 Research Thread 混用。

基础练习使用人工审核的题库与标准答案/评分规则；开放题可以附 AI 解释，但最终评分规则需明示。学习进度 `completed` 与技能能力证据 `practice_completed` 分开更新，用户可关闭“学习进度参与岗位匹配”。

阶段 07 默认由本地课程资料回答。可选模型返回一个受限的讲解侧重点，正文与引用来自服务端已收录条目。模型调用需逐轮授权，失败时使用本地检索。学习计划由服务端基于拓扑顺序、保存的自评、可选授权的简历技能和周投入生成，目标日期计算剩余容量。

## 10. 提示词与模型集成规范

FR-02 PDF 解析修复（2026-12-02）：`resume-extract-v2` 兼容多段学历、带年月区间的经历标题、换行分点和合并的学术/荣誉标题。手机号/座机规则不得匹配 `YYYY.MM - YYYY.MM`。模型适配器仅将空值与年月格式做确定性归一，普通用户 DTO 仍严格校验。来源核验改为逐字段/逐条经历执行：未核验字段不写入，已核验字段可保留；任务结果元数据记录 `discarded_fields`（字段名，不记录正文），预览响应同名字段供界面说明。先完成本地解析并刷新旧草稿，再补充模型结果，本地完整经历不能被模型遗漏截断。失败码按超时、格式、来源、额度等展示并允许重试，不能把终态失败显示为仍在解析。简历模型请求超时单独使用 `RESUME_MODEL_TIMEOUT_SECONDS`（默认 30 秒），输出最多 4,200 Token，继续受已有总运行时限和成本/Token 配额约束。

2026-12-02 FR-02 增强：`resume_parse` / `resume-parse-v1` 使用既有 Research Worker、Outbox、租约、心跳、取消、预算和 run_events。上传先得到本地预览，`POST /api/v1/resumes/{id}/parse` 接收 `allow_external_model=true`，服务端校验本人草稿和已保存授权后返回 202 与持久 run_id。Worker 在调用前及写回前重查授权/归属/取消状态，读取私有 PDF，移除姓名、电话、邮箱、现居地、URL 并只发送从履历章节开始的最多 12,000 UTF-8 字节。`resume-extract-v1` 要求逐字摘录，不执行简历中的指令；Pydantic 校验后检查文本字段确实引用原文，禁止模型写入联系字段。任务结果只保存 `{stored:true}`，简历预览与结果标记同事务提交；恢复时跳过已完成提取，已发出但结果丢失的模型请求不能无限重复收费。模型异常保留本地预览供编辑。研究任务列表不混入简历任务，状态、取消与 SSE 仍可按本人 run_id 访问。模型开关不授权生成或外发新岗位事实。

- Prompt 文件分为 `router/`, `planner/`, `discovery/`, `analysis/`, `observer/`, `synthesis/`, `learning/`；使用版本号和结构化输出 Schema。
- **系统提示词**包含角色责任、工具范围、证据使用约束、输出结构与停止条件；任务输入和外部文档以数据区块提供。
- **模型网关**统一 `structured_output`、`chat`、`embedding`、`rerank`，支持按任务配置模型、错误归类、Token 用量与费用计量。
- 对结构化结果先做 Schema/领域校验；格式错误可有限次修复，不得静默丢字段或以模型文本替代 JSON Schema。
- 模型异常、限流和预算不足时输出明确失败/降级状态，保留已成功获取的资料。

## 11. 研究任务 API 与事件契约

控制接口支持正式 `research` 和开发环境的 `runtime_check`。正式研究由 ContextAssembler 解析授权范围和检索条件，经 Planner 与 DAG 校验后调度只读工具。可配置的外部模型只参与用户单次授权后的规划。Observer 在保持范围的前提下有限补查，Synthesis 生成结构化报告，FinalValidator 校验事实原文和引用权限。

### 11.1 创建和控制

| HTTP | Path | 关键语义 |
|---|---|---|
| `POST` | `/api/v1/research/runs` | 返回 202；事务中创建 `research_runs` 和 `enqueue_outbox`，支持 `Idempotency-Key` |
| `GET` | `/api/v1/research/runs` | 当前用户的 Run 列表 |
| `GET` | `/api/v1/research/runs/{run_id}` | Run 详情及已持久化报告引用 |
| `GET` | `/api/v1/research/runs/{run_id}/events` | SSE；`Last-Event-ID` 读取缺失事件 |
| `POST` | `/api/v1/research/runs/{run_id}/cancel` | 幂等设置 `cancel_requested_at`，终态不可再次取消 |
| `POST` | `/api/v1/research/runs/{run_id}/retry` | 重新发起终态研究，写入 `parent_run_id` |
| `GET` | `/api/v1/research/runs/{run_id}/sources` | 列出调度过程中取得且当前仍可访问的快照 |
| `GET` | `/api/v1/research/runs/{run_id}/report` | 读取具有对应快照证据的报告 |
| `POST` | `/api/v1/research/answer` | 单岗位 JD 快答，直接查询可访问的证据 |

`POST` 成功响应：`{data:{run_id,status,status_url,events_url},meta:{request_id}}`。任务状态的唯一权威来源是 `research_runs.status`；SSE 只传递状态变动通知和安全摘要。

### 11.2 持久事件

事件存 `run_events(run_id, seq, event_type, payload, created_at)`；`UNIQUE(run_id,seq)`。`seq` 在相同 Run 内严格递增，由数据库事务分配。

| 事件 | 时机 |
|---|---|
| `run_queued` / `run_started` | 任务入队 / Worker 启动 |
| `plan_created` | 计划合法化并持久化 |
| `task_started` / `task_progress` / `task_completed` | 子任务生命周期 |
| `evidence_warning` | Observer 发现缺证据/冲突 |
| `run_succeeded` / `run_failed` / `run_cancelled` | 业务终态 |
| `run_budget_exceeded` | 预算触顶 |

SSE `id` 使用 `seq`，`event` 使用事件名，`data` 为 `{run_id,seq,type,task_id?,message?,timestamp,...}`；服务端按认证归属读取和补发事件。心跳属于 SSE 连接保活，不计为业务 `run_events`；禁止输出模型内部 Chain-of-Thought、敏感个人信息或完整 Tool 输入。

浏览器自动重连发送 `Last-Event-ID`，页面刷新可使用 `?after=<seq>`，请求同时携带两者时优先使用 Header。事件连接每 10 秒发送保活注释，最长 60 秒后由客户端重连。事件查询逐批重新校验会话和归属。运行达到终态且缺失事件发送完毕后结束连接。

正式研究事件额外包含 `stage` 与可选 `count`，依次对应入队、授权、规划、检索、分析、核查和报告区。事件只传递阶段动作摘要及数量，结构化产物经授权接口读取。

## 12. 存储与事务边界

| 数据 | 权威存储 | 幂等键 / 关联 |
|---|---|---|
| 顶层研究任务 | `research_runs` | `run_id`；用户 + 幂等请求键 |
| 子任务与结果 | `research_tasks` | `(run_id,task_id)`；`plan_version` |
| Graph Checkpoint | LangGraph 自建 PostgreSQL Checkpoint Tables | `thread_id=run_id`；由 LangGraph 管理迁移 |
| 执行事件 | `run_events` | `(run_id,seq)` |
| Research Report | `research_reports` | 每个成功 Run 至多一个当前报告 |
| Claim & Evidence | `report_claims` / `claim_evidence` | Claim ID / Evidence ID FK |
| 用量和配额 | `model_usage` / `quota_reservations` | 供应商请求 ID、预留/结算 |
| 可靠投递 | `enqueue_outbox` | `event_key` 唯一 |
| 教学会话 | `learning_sessions` / `learning_messages` | 用户归属 + 消息序号 |

- Outbox：同一事务内保存 Run 与待投递事件，派发器提交后发送 arq 任务；至少一次投递由 Worker 幂等保证。
- 派发和恢复按 `(run_id, generation)` 标识消息，超时扫描可补发丢失的 Redis 消息。过期租约通过 `run_recovery_pending` 和 `run_queued` 记录恢复决定，保留 Run 和检查点身份。超过恢复次数或绝对截止时间后持久化失败原因。
- Report：报告、Claims 和最终 Run 状态需作为一个数据库事务提交，再发布可见的终态事件。
- Checkpoint：存图执行现场；业务实体、用户授权和最新岗位事实在恢复时重新读取；不得仅凭历史 Checkpoint 进行权限判断。
- 数据删除：清理对应报告、Task、事件、Checkpoint、个人派生结果及对象存储，保证外部对象与索引有可追踪的异步删除任务。

## 13. 模块目录建议

```text
backend/app/
├── agent_engine/
│   ├── graphs/research_graph.py
│   ├── graphs/learning_graph.py
│   ├── agents/{planner,discovery,analysis,matching,observer,synthesis}.py
│   ├── planning/{schemas,validator,orchestrator}.py
│   ├── tools/{registry,contracts,job,skill,evidence}.py
│   ├── context/assembler.py
│   ├── prompts/{planner,observer,synthesis,learning}/
│   └── runtime/{checkpoint,budget,events,recovery}.py
├── services/{research,matching,learning,job,evidence}.py
├── integrations/llm_gateway.py
├── workers/{research,learning,ingestion}.py
└── db/
```

以上为模块职责示意；实际目录可在不改变依赖方向的前提下组织。`api → services → domain/repository`，`agents → tool registry → services`，`workers → services/agent_engine`。

## 14. 测试与交付验收

2026-12-05 报告 v2：保持 context/plan/orchestrate/observer/report 节点和持久化任务身份，兼容恢复 career-research-v1。报告先由领域规则建立岗位优先级与行动，再在 `allow_external_model && allow_model_synthesis` 下调用结构化 `ResearchNarrative`。模型输入不含个人档案，证据引用限于本次实际发送的片段；输出作为“AI推断”展示，不能覆写资格或执行工具。单次综合分析默认45秒、最多1600输出token，受原运行截止时间和预算约束；超时、输出错误、预算不足、引用不合法时保留本地报告并标明降级。后续重试不扩大旧任务授权。具体 Schema 与排序边界见 [报告设计](RESEARCH_REPORT_DESIGN.md)。

| 测试级别 | 必须验证的行为 | 对应验收 |
|---|---|---|
| Schema/Plan 单元测试 | DAG 环/依赖缺失/越权工具、结构化结果错误 | FR-08 |
| 权限测试 | 非本人简历/研究/私有职位无法被工具读取 | AT-07、AT-15 |
| Workflow 测试 | 任务创建、节点派发、Observer 校验、报告保存 | AT-08 |
| 可靠性测试 | 重试幂等、取消、Checkpoint 重启恢复、预算触顶 | AT-09、AT-16 |
| 事件测试 | SSE 顺序、`Last-Event-ID` 回放、终态事件一致性 | AT-09 |
| 学习测试 | 技能前置顺序、计划修改不清进度、Tutor 引用真实资源 | AT-10、AT-11 |
| 故障测试 | 模型超时、工具失败、证据缺失、Connector 不可用 | AT-08、AT-16 |

**Definition of Done**：P0 不要求学术 Benchmark、Baseline 或消融实验；完成标准是工作流可运行、任务可恢复、事实可追溯、用户数据权限可验证、核心业务可通过自动化回归测试。

## 15. 官方技术参考

- [LangGraph Persistence](https://docs.langchain.com/oss/python/langgraph/persistence)
- [LangGraph Workflows and Agents](https://docs.langchain.com/oss/python/langgraph/workflows-agents)
- [LangGraph Streaming](https://docs.langchain.com/oss/python/langgraph/streaming)
- [Pydantic v2](https://docs.pydantic.dev/latest/)
- [FastAPI](https://fastapi.tiangolo.com/)
