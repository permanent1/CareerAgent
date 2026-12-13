# CareerAgent · 系统架构设计文档

2026-12-11 增强：自主团队、MCP 与 ItemCF 以[批准设计](superpowers/specs/2026-12-11-autonomous-agents-mcp-recommendation-design.md)为本次变更规范。原固定 DAG 作为未授权/模型不可用时的本地执行路径保留。自主模式采用 Supervisor 动态委派、各角色独立模型工具循环、同伴消息及有界轮次，运行状态和工具结果仍经过可信领域服务和持久任务日志。MCP Web Server 独立进程，仅提供公开网页 Search/Fetch，不拥有用户数据库权限。推荐按权限过滤后、分页前完成；协同数据仅取活跃且明确授权用户的公开/成员共享岗位交互。部署参见 DEPLOYMENT 的本次增强说明。

2026-12-05 研究报告补充（FR-08/09）：Synthesis 在本地可信领域服务中构建逐岗位决策、资格对照、技能证据缺口和准备行动；新增可选结构化模型分析回答本次问题与岗位取舍，模型不能修改本地资格结论或执行投递。`research_decision.py` 与版本化 `research_synthesis.py` 分离领域判断和模型文字。外发上下文只含用户本次问题及最小岗位证据，不含档案、匹配条件或简历证明。超时、预算、结构及引用错误降级为本地报告。无新增运行依赖或数据库迁移，详见 [报告设计](RESEARCH_REPORT_DESIGN.md)。

> **Architecture Design Document（ADD）**  
> 状态：**系统架构实施基线**｜更新：**2026-10-28**  
> 规范路径：`docs/ARCHITECTURE.md`｜需求基线：[`PRD.md`](./PRD.md)  
> 目标读者：开发者、Codex/AI Coding Agent、系统设计与运维人员

2026-12-02 部署补充：现有多项目服务器采用独立 `/careeragent/` 入口、systemd API/Worker/Scheduler 和专用 PostgreSQL/Redis/S3 容器，详见 [服务器部署](SERVER_DEPLOYMENT.md)。`PUBLIC_BASE_URL` 只保存 origin，`WEB_BASE_PATH` 与前端构建前缀处理子路径，保持 CSRF 校验与 `/api/v1` 契约。官方网页采集通过受控 CLI 调用同一 Job Service，以独立于个人导入的去重空间保存；按明确授权向登录成员共享经核对的版本，不替代正式的匿名公开来源授权登记和队列 Connector。

---

## 0. 架构决策与工程约定

### 0.1 一句话架构

**Modular Monolith + Async Workers + LangGraph**：采用模块化单体 FastAPI 提供产品服务，用 Redis 队列分离耗时任务，以 LangGraph 实现可恢复的复杂 AI 研究工作流，PostgreSQL 作为业务权威数据源、pgvector 支撑语义检索，Vue 3 提供多用户 Web 界面。

**执行边界**：应用服务（Application Services）负责岗位筛选、访问控制、职位归一化、订阅和状态变更；Agent Runtime 负责研究规划、复杂证据推理、工具调用与学习辅导。两者通过显式服务接口协作。

### 0.2 技术选型与工程依据

| 技术领域 | 选型 | 选择理由 |
|---|---|---|
| 应用架构 | Modular Monolith + Async Workers | 通过清晰的领域模块共享事务模型，API 与 Worker 分别扩容，保持开发、部署和运维效率 |
| 前端 | Vue 3 + TypeScript + Vite | 组件化开发、强类型接口与高效构建，适合交互密集的求职工作台 |
| UI 与数据可视化 | Tailwind CSS + Naive UI + ECharts + Vue Flow | 支持响应式界面、市场图表、技能先修关系及研究任务可视化 |
| API 与业务服务 | Python + FastAPI + Pydantic v2 | 统一 Python AI 生态与 Web 业务，提供异步 I/O、OpenAPI 契约和结构化校验 |
| 数据访问与迁移 | SQLAlchemy 2.x + Alembic | 提供类型化 ORM、事务一致性和可审计的数据库 Schema 演进 |
| Agent Orchestration | LangGraph | 使用有状态 Graph 组织任务路由、计划、并行执行、Checkpoint 与 Human-in-the-loop |
| LLM Integration | 统一 Model Gateway / Provider Adapter | 管理模型能力、结构化输出、超时重试、用量统计和供应商切换 |
| 关系数据与语义检索 | PostgreSQL + pgvector | 同时承载业务事务、招聘证据、向量召回与技能关系数据 |
| 检索排序 | 结构化过滤 + 中文词法召回 + Dense Retrieval + RRF + Reranker | 结合精确招聘资格约束、中文术语匹配和跨表达语义相关性 |
| 异步任务与调度 | Redis + arq + Scheduler | 实现职位采集、研究执行、简历解析和消息通知的异步解耦与并发控制 |
| 文件与证据存储 | S3 兼容对象存储 | 支持私有简历、不可变原文快照和导出文件的统一访问与生命周期管理 |
| Agent Observability | OpenTelemetry + 结构化日志 + LangSmith（可选） | 关联 HTTP、队列、模型、工具调用与 LangGraph Run 的分布式执行轨迹 |
| 测试和交付 | pytest + Vitest + Playwright + GitHub Actions + Docker Compose | 构建单元、契约、端到端测试以及可复现的自动化交付流程 |

**仓库规范**：`README.md` 与 `AGENTS.md` 位于仓库根目录；所有产品与技术设计文档存放于 `docs/`。`AGENTS.md` 是 Codex 的仓库级执行规则入口，引用 `docs/PRD.md`、`docs/ARCHITECTURE.md` 与后续实施规范。

### 0.3 统一技术契约

| 项目 | 约定 |
|---|---|
| API | `/api/v1`；OpenAPI 为前后端契约；内部域服务禁止直接调用路由函数 |
| 数据字段 | API JSON 使用 `snake_case`；前端由类型生成或适配层转换 |
| 主键 | UUID；外部职位另保留 `(source_id, source_job_id)` 唯一身份 |
| 时间 | PostgreSQL `timestamptz` UTC；API ISO 8601；前端本地化展示 |
| 空值 | `null/unknown`；禁止虚构薪资、发布时间、学历或核验结果 |
| 身份 | 访客/注册用户/管理员；服务端校验所有私有资源所有权 |
| 幂等 | 重要 POST 可使用 `Idempotency-Key`；Worker 副作用使用唯一约束或事务幂等 |
| 日志 | JSON + `request_id`/`run_id`；禁止记录密钥、完整简历或敏感模型输入 |
| 错误 | `{error:{code,message,request_id,details?}}`；不暴露内部堆栈 |
| 可追溯性 | 重要结论关联 `evidence_id` → `snapshot_id` → `source_url` |
| 数据可见性 | `public` 与 `private` 明确区分；用户手动导入默认 `private` |

---

## 1. 整体架构图：五层模型

```mermaid
flowchart TB
    subgraph U["① 用户交互层"]
      WEB["Vue 3 Web · 岗位广场 / AI 研究 / 学习中心 / 我的投递 / 个人中心"]
      ADMINUI["运营管理后台"]
    end
    subgraph A["② 应用服务层 · FastAPI"]
      HTTP["HTTPS REST API · Auth / RBAC / Rate Limit"]
      APPS["Job / Profile / Match / Learning / Application / Notification Services"]
      RUNAPI["Research Run API · SSE Event API"]
      ADMIN["Admin / Moderation Service"]
    end
    subgraph C["③ 业务执行与智能协作层"]
      BUSINESS["Application Domain Services · 规则/检索/匹配/知识依赖"]
      QUEUE["Redis Queue · Scheduler · Background Workers"]
      GRAPH["LangGraph · Router / Planner / Orchestrator"]
      AGENTS["Discovery / Analysis / Matching / Observer / Synthesis"]
      TEACHER["Learning Agent · RAG 教学与计划解释"]
    end
    subgraph T["④ 知识与工具层"]
      SEARCH["Hybrid Search · SQL · Rerank · Skills/Graph"]
      TOOL["Tool Registry · Authorized Job Connectors · Resume Parser"]
      GATEWAY["LLM / Embedding Gateway · ContextAssembler"]
      MEMORY["Evidence Resolver · Profile / Memory Gateway"]
    end
    subgraph D["⑤ 数据基础层"]
      PG[("PostgreSQL：用户 / 职位 / 证据 / 学习 / 研究 / 通知")]
      VEC[("pgvector + 文本索引")]
      REDIS[("Redis：任务队列 / 限流 / 缓存")]
      FILE[("私有对象存储：简历 / JD 原文 / 不可变快照")]
      CKPT[("PostgreSQL：LangGraph Checkpoints / Run Events")]
    end
    WEB --> HTTP
    WEB --> RUNAPI
    ADMINUI --> ADMIN
    HTTP --> APPS
    RUNAPI --> QUEUE
    APPS --> BUSINESS
    APPS --> QUEUE
    ADMIN --> BUSINESS
    QUEUE --> GRAPH
    GRAPH --> AGENTS
    GRAPH --> TEACHER
    GRAPH --> SEARCH
    AGENTS --> TOOL
    AGENTS --> SEARCH
    TEACHER --> SEARCH
    TEACHER --> GATEWAY
    GRAPH --> GATEWAY
    GRAPH --> MEMORY
    BUSINESS --> PG
    BUSINESS --> VEC
    BUSINESS --> FILE
    BUSINESS --> REDIS
    SEARCH --> PG
    SEARCH --> VEC
    TOOL --> PG
    TOOL --> FILE
    MEMORY --> PG
    QUEUE --> REDIS
    GRAPH --> CKPT
    RUNAPI --> CKPT
```

**五层职责**：

1. **用户层**：搜索、收藏、求职研究、岗位驱动学习、个人数据管理以及后台审核；移动端主要流程可用。
2. **应用服务层**：统一鉴权、权限、配额、DTO 验证和业务路由；研究接口只负责创建/查询任务、输出 SSE，不直接执行长任务。
3. **执行层**：确定性逻辑支撑高频业务；Worker 承担数据采集、提醒、文件解析、研究与学习异步任务；LangGraph 协调按需启用的专业 Agent。
4. **知识工具层**：通过受控接口提供岗位/技能检索、来源访问、简历解析、证据核验、模型调用和上下文组装；拒绝越权的工具调用。
5. **数据层**：PostgreSQL 保存唯一可信业务状态，向量/文本索引用于查找，Redis 不是持久事实来源，私有文件/快照可追溯，Checkpoint 与 Run Events 单独存储。

**架构原则**：图表示的是逻辑边界，并不要求每个框都是独立进程。首版物理部署通常只有 `web`、`api`、`worker`、`scheduler`、`postgres`、`redis`、`object-storage` 等服务。

---

## 2. 全局链路图：从用户请求到结果与持续使用

```mermaid
flowchart TD
    INPUT["① 用户搜索职位 / 上传简历 / 发起研究 / 创建学习计划"]
    API["② FastAPI：认证 · 授权 · 业务校验 · 配额"]
    CONTEXT["ContextAssembler：授权档案 / 目标岗位 / 证据 / Token 预算"]
    ROUTE{"需要长任务或多步推理？"}
    DIRECT["③A 直接业务服务：SQL / Hybrid Search / 收藏 / 进度"]
    SIMPLE["③B 简单 AI：受控 RAG / JD 解释 / 学习答疑"]
    PLAN["④ Planner：结构化任务 DAG"]
    SCHED["Orchestrator：依赖 / 并发 / 重试 / 预算"]
    SPECIAL["Discovery / Analysis / Matching"]
    OBS["Observer：时间 / 来源 / 冲突 / 缺失证据"]
    REDO{"需要且允许补查？"}
    SYNTH["Synthesis：报告 / 证据 / 技能差距 / 行动"]
    OUT["⑤ 输出结果 · 收藏职位 · 保存学习计划 · 订阅更新"]
    EVENTS["持久化 Run / Event / Report / Evidence · SSE 回放"]
    CHANGE["后台定时核验职位 → 生成变化事件 → 站内通知"]
    INPUT --> API
    API --> ROUTE
    ROUTE -->|普通业务| DIRECT --> OUT
    ROUTE -->|简单 AI| CONTEXT --> SIMPLE --> OUT
    ROUTE -->|复杂研究| CONTEXT --> PLAN --> SCHED --> SPECIAL --> OBS --> REDO
    REDO -->|是且未超额| SCHED
    REDO -->|否或无法继续| SYNTH --> OUT
    PLAN -.-> EVENTS
    SCHED -.-> EVENTS
    SPECIAL -.-> EVENTS
    OBS -.-> EVENTS
    OUT --> EVENTS
    CHANGE --> OUT
```

**链路解读**：

1. **用户输入**：查询真实岗位、比较多个企业的 JD、申请个性化学习计划或管理收藏/投递。
2. **接口与上下文**：FastAPI 验证身份、资源归属、可用额度；复杂 AI 请求由 ContextAssembler 整理当前授权信息，避免把所有简历和历史聊天一次塞入模型。
3. **简单执行**：普通读写直接进入服务层；简单 AI 解释使用受限检索/工具，减少延迟和费用。
4. **多 Agent 协作**：复杂研究使用 Planner→Orchestrator→专业工作者→Observer→Synthesis；证据不足时限次补查，不无限循环。
5. **输出与持续使用**：事实、建议和不确定性分别呈现；研究报告保存，用户能收藏/投递/学习/订阅；后台更新触发下次访问。

**运行约定**：ContextAssembler 仅参与需要模型上下文的任务；SSE 对已持久化的 `run_events` 提供可续读的事件流，Agent Worker 以 `run_id` 在后台独立运行。

---

## 3. 部署拓扑与目录设计

### 3.1 部署图

```mermaid
flowchart LR
    USER["Browser"] --> PROXY["HTTPS Reverse Proxy / TLS"]
    PROXY --> WEB["Vue Static Frontend"]
    PROXY --> API["FastAPI API"]
    API --> PG[("PostgreSQL + pgvector")]
    API --> REDIS[("Redis")]
    API --> FILE[("Private Object Storage")]
    API --> EVENT["SSE: Run Event Reader"]
    EVENT --> PG
    WORKER["Background Workers: Research / Ingest / Learning"] --> REDIS
    WORKER --> PG
    WORKER --> FILE
    WORKER --> LLM["Cloud LLM / Embedding APIs"]
    SCHED["Single Scheduler"] --> REDIS
    HEALTH["Monitoring / Alerting"] -.-> API
    HEALTH -.-> WORKER
    HEALTH -.-> PG
```

- 部署单位初期是 **API、Worker、Scheduler**，共用 `backend` 源代码与数据库模型；不在 API 进程内启动唯一的 Scheduler，以避免多副本重复跑定时任务。
- 同一数据库可包含多个独立表/Schema（业务表、运行事件、Checkpoint），但必须有隔离的迁移和访问边界。
- Worker 可分队列 `research`、`ingestion`、`learning`、`notification`；按真实负载扩容 Worker，不必先拆微服务。
- 仅反向代理公开 HTTPS；数据库、Redis、对象存储、管理指标不应直接暴露公网。
- 本地开发可使用 Docker Compose；生产环境应配置持久卷、备份和受控升级。

### 3.2 建议仓库结构

```text
career-agent/
├── README.md                        # 项目介绍、启动与部署指南
├── AGENTS.md                        # Codex 仓库级开发规则
├── docs/
│   ├── PRD.md
│   ├── ARCHITECTURE.md
│   ├── AGENT_DESIGN.md               # 后续编写
│   ├── DATA_SCHEMA.md                # 后续编写
│   ├── PLAN.md                       # 后续编写
├── frontend/
│   ├── src/
│   │   ├── pages/                   # jobs/research/learn/applications/settings/admin
│   │   ├── components/
│   │   ├── api/                     # OpenAPI 类型/客户端
│   │   ├── stores/
│   │   └── router/
│   └── package.json
├── backend/
│   ├── app/
│   │   ├── api/v1/                 # thin controllers
│   │   ├── core/                   # config/auth/permissions/errors
│   │   ├── domain/                 # entities, enums, pure rules
│   │   ├── services/               # user/job/match/learn/research/application/notify
│   │   ├── repositories/           # DB and object store access
│   │   ├── agents/                 # graphs/nodes/planner/observer/context
│   │   ├── tools/                  # tool registry and permissions
│   │   ├── retrieval/              # lexical/vector/RRF/reranker
│   │   ├── connectors/             # authorized job sources
│   │   ├── pipelines/              # parsing/dedup/snapshots/skills
│   │   ├── workers/                # queue consumers and scheduler jobs
│   │   ├── integrations/           # model gateway, email, storage
│   │   └── db/                     # models/session/migrations
│   ├── tests/
│   └── pyproject.toml
├── tests/                             # E2E and security scenarios
├── infra/                             # compose, proxy, monitoring config
├── .github/workflows/                # CI/CD
├── docker-compose.yml
├── .env.example
└── .gitignore
```

**依赖方向**：`api → services → domain/repositories`；`agents → tools/services`；`workers → services/agents`。不允许业务 Service 反向导入 API 路由；Agent 不得直接任意访问 ORM Session 或访问全库。

---

## 4. 模块交互与契约边界

| 交互链路 | 接口契约 | 关键工程机制 |
|---|---|---|
| Web → API | OpenAPI / JSON DTO / 统一错误码 | TypeScript API Client 生成、访问控制、请求追踪 |
| Web → Research Events | SSE / `Last-Event-ID` / `run_id` | 可重放的任务事件、终态一致性、断线续读 |
| API → Application Services | Pydantic DTO / Domain Service Interface | 事务管理、领域规则、身份与资源归属校验 |
| Application Services → Repositories | Typed Repository Interface | SQLAlchemy Unit of Work、数据库迁移与索引 |
| API → Async Workers | `run_id`、任务类型、Idempotency Key | Transactional Outbox、重试、并发控制与取消 |
| LangGraph → Tool Registry | JSON Schema / Pydantic Tool Contracts | 工具白名单、授权上下文、超时、审计与副作用治理 |
| Retrieval → Job / Evidence Store | `job_id`、`snapshot_id`、检索分数及引用 | 版本一致性、可见性过滤、RRF 融合排序 |
| Learning → Skill Graph | `skill_id`、先修边、岗位关联与用户进度 | Skill Taxonomy、DAG 校验、先修排序 |
| Agent → Model Gateway | Model Request/Response / Structured Output | 提示词版本、Token 计量、错误处理和成本预算 |

**依赖管理**：使用 `pyproject.toml`、前端 lockfile 和容器镜像标签固定依赖；通过接口适配层管理模型服务、招聘数据源与存储组件的演进。

---

## 5. 核心模块与职责边界

| 模块/服务 | 输入 | 输出/副作用 | 约束 |
|---|---|---|---|
| Auth/Profile | 注册信息、简历、偏好 | 私有账户与档案 | 完整所有权校验、隐私授权 |
| Job Source Registry | 来源配置、权限/许可信息 | 可用来源列表 | 未许可来源不可自动抓取 |
| Ingestion Pipeline | 源数据或用户导入 | 规范岗位、快照、证据 | 幂等导入、可审计版本 |
| Job Service | 筛选参数/职位 ID | 公开/私有职位 DTO | 来源状态与可见性规则 |
| Retrieval Service | Query、过滤条件 | 候选岗位 ID/证据 | 硬过滤优先，来源权限传递 |
| Matching Service | 用户档案、岗位 ID | 三态资格、排序理由、差距 | 不输出录用概率 |
| Research Service | 用户研究请求 | `run_id` / Report | 异步执行、权限/配额控制 |
| Agent Engine | 研究目标、受控上下文 | 任务执行事件/结论 | Tool Registry、预算限制 |
| Learning Service | 岗位技能、用户基础、时间预算 | 图谱、计划、进度、练习 | JD 原文要求与建议分离 |
| Application Service | 收藏、岗位关联或站外手动投递、阶段变更 | 私有求职行动记录及阶段事件 | 关联岗位记录幂等；手动记录独立于岗位库；投递状态由用户维护 |
| Subscription/Notification | 订阅规则、岗位变化事件 | 站内消息 | 去重与退订 |
| Admin Service | 审核/纠错/反馈 | 版本修订、内容状态、审计 | 管理权限、默认不读取私有简历 |
| Analytics Service | 业务事件 | 聚合统计 | 不存完整敏感原文 |

**执行分类**：
- **同步低成本**：分页搜索、读取详情、收藏、进度更新、站内通知查询。
- **异步可靠任务**：源同步、PDF 解析、JD 分析、研究报告、批量嵌入、学习计划生成、通知匹配。
- **流式交互**：短 AI 答疑可以在授权下使用 SSE/流响应；研究长任务始终有持久 `run_id`。

---

## 6. 招聘数据接入、质量与证据模型

### 6.1 独立的数据更新管线

```mermaid
flowchart LR
  S["Authorized API / Official Careers / Private User Import"]
  V["Source Policy & Fetch Validation"]
  P["HTML/JSON/PDF Parser"]
  N["Field Normalizer / JD Skills"]
  D["Dedup & Entity Resolution"]
  E["Immutable Snapshot + Evidence"]
  J["Job Upsert / Status / Version"]
  I["Text/Vector Index Updates"]
  Q["Change Event → Subscriptions → Inbox"]
  S --> V --> P --> N --> D --> E --> J --> I
  J --> Q
```

- **Connector contract**：`source_id, source_job_id, source_url, fetched_at, raw_payload, fetch_status, etag/last_modified?`，加上来源许可、请求频率和访问策略。
- **来源白名单**：初期可选官方或许可访问的 Greenhouse/Lever/Ashby 求职页面等；**实际启用前逐源核对服务条款/展示权利**。国外 ATS 并非国内岗位覆盖保证。
- **安全抓取**：目标 URL 白名单/域名校验、DNS/IP 校验、防 SSRF（拒绝内网/本地/云元数据地址）、限制重定向与响应大小、下载超时；不执行不可信网页脚本。
- **用户私有导入**：进入 `user_imports` 或 `jobs.visibility=private`，永不自动并入公共库；若申请公开，须审核来源权利并明确可展示范围。
- **幂等策略**：优先 `(source_id, source_job_id)` 唯一；跨来源候选同职仅标关联或归并策略，保留来源事实；`content_hash` 相同不创建新业务版本。
- **时间语义**：发布日期 `posted_at` 不等于采集时间 `first_seen_at`；单独保留 `last_verified_at` 和原始来源更新时间。
- **核验状态**：`open_confirmed / closed_confirmed / stale / unverified / suspected_removed`。采集错误只产生 `fetch_failed`，不能直接把岗位设成 `closed_confirmed`。
- 国内公开岗位使用 `python -m app.ingest_jobs --feed <file>` 导入授权 JSON 数据，按来源职位 ID 增量更新。所有公开读取和向量索引均校验 `job_sources.market='CN'` 与 `jobs.country_code='CN'`。旧 Jobicy 来源停止同步并下线。推荐视图只显示近期已核验的开放职位。
- **Evidence Store**：从 JD 到字段/结论的定位链 `claim -> evidence -> snapshot -> source`，存来源片段、偏移/定位、核验时间、可信度说明；官方要求与 AI 建议分表或分类型保存。
- **Change Event**：对比结构化字段与快照，产出 `new/updated/removed_suspected/closed_confirmed`；基于 `(job_id, change_type, content_hash)` 等唯一约束做通知去重。

### 6.2 展示授权与原始内容

使用相应来源允许的元数据、摘要或引用；若无转载权限，只展示必要结构化信息与原站链接。保留证据快照用于核验并实行访问控制，不意味着可以公开转载第三方原文。必要时清理不具备保存权利的内容。

---

## 7. 核心数据模型（逻辑层）

完整 DDL/索引由后续 `docs/DATA_SCHEMA.md` 定义；这里先固定领域实体及关键关系，避免前后端和 Agent 自行发明数据语义。

| 领域 | 核心表（建议） | 关键关系/不变量 |
|---|---|---|
| 账户 | `users`, `sessions`, `auth_tokens`, `user_consents` | 所有私有数据归属用户，令牌短期且可吊销 |
| 个人档案 | `user_profiles`, `resumes`, `user_skills` | 上传文件私有；技能带证据来源与用户确认状态 |
| 招聘 | `job_sources`, `companies`, `jobs`, `job_snapshots`, `source_sync_runs` | 来源 ID 唯一；快照不可变；状态含核验与尝试时间 |
| 证据 | `evidence_items`, `job_skill_requirements`, `research_claims`, `claim_evidence_links` | 结论引用要能回溯真实快照 |
| 检索 | `job_text_documents`, `job_embeddings` | 文本版本、Embedding 模型/维度必须可识别 |
| 研究 | `research_runs`, `research_tasks`, `run_events`, `research_reports` | `run_id` 对应用户及执行状态；事件带序号 |
| Agent State | `graph_checkpoints` 等 LangGraph 管理表 | thread_id/run_id 受业务访问控制 |
| 学习 | `skills`, `skill_aliases`, `skill_prerequisites`, `learning_resources` | 技能有 canonical ID；先修图无循环 |
| 学习进度 | `learning_plans`, `learning_plan_items`, `user_skill_progress`, `learning_sessions`, `practice_attempts` | 学习过程私有且可恢复 |
| 求职/通知 | `saved_jobs`, `applications`, `job_subscriptions`, `job_change_events`, `notifications` | 收藏幂等、订阅可取消、通知去重 |
| 运营 | `user_feedback`, `admin_audit_logs`, `usage_counters`, `product_events` | 审核记录可追踪；用户可请求删除私有信息 |

**重要约束**：
- 以 UUID 存业务主键，外部 Job ID 仅作为 source-scoped ID。
- `evidence` 引用的 `snapshot_id` 不得因源站修改而被就地改写。
- `private` 岗位必须有 `owner_user_id`，查询始终受用户权限范围约束。
- `learning_plan_items` 引用技能节点/资源；用户手动修改计划不会破坏已有进度。
- `research_runs.status`、`run_events.seq` 和 Checkpoint 是三类不同状态数据，不能相互替代。
- 对私有记录删除要考虑从索引、文件、缓存和衍生数据中的级联清理，备份清理周期由政策说明。

---

## 8. 检索、RAG 与岗位匹配

### 8.1 检索管线

`Query → Query Understanding → Auth Scope + Hard Filters → Lexical Retrieval / Vector Retrieval → RRF Fusion → Optional Rerank → Evidence Resolver → Result DTO`

- **Hard Filters**：城市、届别、招聘类型、学历、公司、是否公开及岗位状态，必须在候选检索阶段强制执行或结果回收前再次校验。
- **Lexical**：精确的公司/职位/技术名与中文关键词。可以结合 PostgreSQL `pg_trgm`、规范化 token 字段与经过验证的中文分词索引；不能将英文 FTS 当作中文全能方案。
- **Vector**：职位语义向量，保存 embedding 模型 ID 与版本；候选召回不覆盖用户硬条件。
- **Fusion**：RRF 依据排名融合而非混加不可比较的相似度分数。
- 阶段 03 的语义分支使用 pgvector 对授权公开岗位的当前快照执行余弦召回。索引构建由 `app.embed_jobs` 显式运行。只有明确启用查询外发时，公开范围的查询才会交给配置的模型端点。私有内容与包含私有岗位的搜索使用本地关键词。
- **Rerank**：对小规模候选按语义/关键条件重排；若模型费用或服务不可用可降级为融合排序。
- **Evidence**：只在召回后读取最小必要的 JD 片段和核验字段；生成回答时附证据 URL/快照引用。

### 8.2 匹配引擎

1. **资格判断**：`eligible / ineligible / unknown` 三态（因学历、届别、经验等明示条件）。
2. **技能匹配**：覆盖 JD 必备技能、加分技能、项目经验证据；识别同义词与知识层级。
3. **偏好匹配**：用户允许使用的地区、方向等偏好，不能压倒明确的硬门槛。
4. **解释**：输出满足项、缺口、未知项及来源。匹配指数用于内部排序，可选择展示分项但不标识为录用概率。
5. **降级**：缺少简历时显示通用职位推荐；模型失效时展示确定性资格与岗位要求。

**职责边界**：匹配计算归 `MatchingService`；Matching Agent 可以调用工具解释复杂履历，不得直接修改资格结果或绕过个人授权。

阶段 04 用本地规则从 JD 的要求段落判断学历、毕业年份和经验门槛，并通过现有快照保留依据。优先项和加分项不作为硬门槛。技能按自评、简历佐证、练习记录和外部证明显示来源。推荐排序使用明确冲突、技能证据与偏好。PDF 文本提取在有超时的独立进程运行。FR-02 增强使用已有运行队列的 `resume_parse` 工作流：先保留本地预览，再按持久授权及逐次授权外发限长履历片段。姓名、联系方式、现居地及 URL 在本站提取和移除；请求上下文不包含原 PDF。运行、任务、预算和续读事件沿用研究基础设施，任务结果仅存已写回标记，实际预览位于本人简历记录中。模型完成后仍须人工确认档案。DeepSeek 使用 JSON Object 输出及显式 Schema 提示，Pydantic 和原文引用校验在本站执行。

---

## 9. LangGraph Agent 引擎设计

### 9.1 Agent 工作流组件与实现形态

| 节点/组件 | 实现形态 | 职责 |
|---|---|---|
| Intent Router | 规则优先 + LLM 兜底 | 普通业务 / 简单 AI / 复杂研究分类 |
| ContextAssembler | 确定性服务 | 组装授权档案、目标职位、证据、Token 预算 |
| Planner | LLM + 结构化 Schema | 输出受约束的任务 DAG 与研究成功条件 |
| PlanValidator | 确定性 | 检查任务 ID、环、依赖、可用工具、数量/预算 |
| Orchestrator | 确定性 LangGraph 节点 + Worker | 就绪任务调度、并发限制、状态记录、有限重试 |
| Discovery | LLM + 授权查询工具 | 发现职位和来源补查，不编造未发现的职位 |
| Analysis | SQL/Python + LLM 综合 | JD 共性技能、趋势和对比分析 |
| Matching | MatchingService + 可选 LLM | 个人履历与资格条件对照 |
| Observer | 确定性检查 + 可选 LLM Judge | 来源、时效性、冲突、结论证据覆盖 |
| Synthesis | LLM 结构化输出 | 事实/推断/建议分离、生成报告 |
| Learning Agent | LLM + 知识检索/技能工具 | 根据现有学习计划解释、答疑和生成练习 |

**优化原则**：短任务尽可能调用服务，而不是堆叠 6 个 Agent。Deep Agents/Skills 是可选 Harness 扩展；不必与 LangGraph 形成两套重复编排层。

### 9.2 推荐 Research Graph

```mermaid
flowchart TD
    START["START"] --> ROUTE{"Intent Router"}
    ROUTE -->|simple| DIRECT["Tool / RAG Response"]
    ROUTE -->|complex| CONTEXT["ContextAssembler"]
    CONTEXT --> PLANNER["Planner"]
    PLANNER --> VALIDATE{"Plan Valid?"}
    VALIDATE -->|no, bounded retry| PLANNER
    VALIDATE -->|yes| ORCH["Orchestrator"]
    ORCH --> WORKERS["Ready Tasks: Discovery / Analysis / Matching"]
    WORKERS --> OBS["Observer"]
    OBS --> CHECK{"Missing evidence & budget left?"}
    CHECK -->|yes, bounded| ORCH
    CHECK -->|no| SYN["Synthesis"]
    DIRECT --> SAVE["Persist Output + Events"]
    SYN --> SAVE
    SAVE --> END["END"]
```

### 9.3 任务结构与状态（示意契约）

```json
{
  "run_id": "uuid",
  "user_id": "uuid",
  "input": {"question": "比较我收藏的 Agent 岗位", "job_ids": ["uuid"]},
  "plan": {
    "tasks": [
      {"task_id": "find", "type": "discovery", "depends_on": [], "tool_allowlist": ["job_search"]},
      {"task_id": "compare", "type": "analysis", "depends_on": ["find"], "tool_allowlist": ["job_get", "job_stats"]},
      {"task_id": "match", "type": "matching", "depends_on": ["find"], "tool_allowlist": ["match_jobs"]}
    ]
  },
  "budget": {"max_steps": 24, "max_tool_calls": 40, "max_replans": 2, "max_cost_usd": 1.0},
  "evidence_refs": [],
  "status": "queued"
}
```

示例额度仅用于说明 Schema，**不是默认定价或对外可用次数承诺**；实际值由环境配置、模型成本与用户配额决定。Planner 结果先校验再运行；任务 ID 固定且不能引用不存在的依赖；拒绝 DAG 环与未知工具。

### 9.4 状态与持久化

**业务 Run 状态机**：

`queued → running → succeeded | failed | cancelled | budget_exceeded`；
`running → awaiting_input`（仅当需要用户补充/审批），恢复后回 `queued/running`；
`running → recovery_pending`（Worker 意外终止）→ 由恢复程序重入或安全失败。

- **Checkpointer**：使用 PostgreSQL 持久化 LangGraph `thread_id = run_id` 的图状态，允许恢复节点；必须指定一致性策略，关键任务采用适当的持久写入模式。
- **Run 表**：记录用户可见的业务状态、配额、输出报告 ID、最近心跳及取消请求。
- **Run Events 表**：记录执行过程事件、序号与安全摘要；独立于模型 Token 流。
- **Memory**：跨会话求职偏好存应用数据库或 LangGraph Store，并须经用户确认，不能把单次推测当成事实。
- **重试**：工具只读调用可做指数退避；写入/通知等有副作用操作必须用幂等键；恢复后不能重复发送提醒或重复扣费。

### 9.5 Context Engineering

输入信息分四类：

1. 任务上下文：问题、限制条件、当前计划与已完成任务摘要。
2. 用户上下文：只有本任务授权需要的求职偏好与简历技能；个人联系方式默认过滤。
3. 证据上下文：检索得到的相关 JD 片段、来源、快照和核验状态。
4. 记忆上下文：用户明确确认、可撤销的长期偏好（P1）。

优先**检索与引用**，长结果落到安全存储并保留引用，不把所有原文无限累积到 Prompt。Agent Worker 各自使用受限上下文和工具权限。压缩后的事实仍需保留原始证据 ID。

### 9.6 Agent 输出与 Observer 规则

Synthesis 输出结构建议包含 `summary`, `findings[]`, `claims[]`, `evidence_refs[]`, `unknowns[]`, `recommended_jobs[]`, `skill_gaps[]`, `actions[]`, `generated_at`。

Observer 要校验：证据指向正确快照、关键字段未杜撰、核验时间未被误写为发布日期、学历/届别规则没有冲突、学习建议没有冒充 JD 要求、研究结论没有跨用户泄露信息。证据不足时反馈缺口；超过限制则输出保留意见，不循环到满意为止。

---

## 10. 岗位学习中心：知识体系与 Learning Agent

### 10.1 核心学习链路

```mermaid
flowchart TD
    JOB["单岗位 / 收藏岗位 / 目标方向"] --> EXTRACT["JD Skill Extraction"]
    EXTRACT --> NORMAL["Skill Taxonomy + Aliases"]
    NORMAL --> GRAPH["Prerequisite Graph · 先修边"]
    PROFILE["User Profile + Self Assessment"] --> GAP["Skill Gap Service"]
    GRAPH --> GAP
    GAP --> PLAN["Learning Planner：先修排序 + 用户时间预算"]
    PLAN --> TASK["用户可编辑的学习任务"]
    TASK --> RESOURCE["资源检索 + AI Tutor + 基础练习"]
    RESOURCE --> PROGRESS["进度/练习记录/技能证据"]
    PROGRESS --> GAP
```

### 10.2 学习系统组件

- **SkillTaxonomyService**：canonical `skill_id`、中文/英文别名、类别与层级；将 JD 提取的技能标注 `required/preferred/inferred_prerequisite`。
- **SkillGraphService**：`skill_prerequisites(skill_id, prerequisite_skill_id)`；禁止自环/环形依赖；提供 DAG 拓扑排序及按岗位剪枝的可视化数据。
- **SkillGapService**：对比岗位明确要求与个人技能证据，输出已具备/待验证/待学习；不能把“已看完视频”当作实战技能。
- **LearningPlanner**：先用确定性先修约束排序，再调用 LLM 生成通俗任务描述、建议学时与实践建议；重新生成不会覆盖用户已完成任务。
- **LearningResourceService**：资源链接、许可证/可转载状态、资源审核时间、难度、语言、所属技能；失效资源可反馈。
- **LearningAgent**：针对具体技能进行 RAG 辅导、追问、面试讲解与基础练习；默认只能读授权的学习资料和用户同意的学习记录。
- **ProgressService**：记录计划状态、笔记、自评、练习结果、已确认能力；允许用户关闭“学习进度影响匹配”。

### 10.3 知识内容可信度与降级

- 岗位明确要求的技能**必须有原始 JD 证据**；学习体系推荐的前置技能是平台建议。
- 资料优先官方文档或有许可的资源；无法抓取原文时只保留标题/外链/人工审核摘要。
- 知识图谱数据不足时降级为技能树和任务列表，不影响基本学习功能。
- 模型不可用时展示预存知识卡、资源、计划和用户笔记；不凭空制造来源。
- AI 导师不执行任意用户代码；后续如添加在线执行，必须独立沙箱、安全配额与审计。

---

## 11. API 契约与客户端交互

### 11.1 REST API 草案

| 方法 | 路径 | 功能 | 认证 |
|---|---|---|---|
| `POST` | `/api/v1/auth/registration-access` | 服务端验证注册口令并限频，返回 10 分钟一次性注册凭证 | 否 |
| `POST` | `/api/v1/auth/register` | 提交用户名、密码及注册凭证，201 创建普通用户和档案 | 否 |
| `GET` | `/api/v1/admin/users` | 管理员按用户名/邮箱搜索、分页查看账号基础信息，不返回密码 | 管理员 |
| `PATCH` | `/api/v1/admin/users/{id}` | 修改用户名、密码、角色与启停状态；版本检查、会话撤销、脱敏审计 | 管理员 + CSRF |
| `POST` | `/api/v1/auth/login` | 登录并设置会话 Cookie | 否 |
| `GET` | `/api/v1/auth/options` | 返回本地管理员登录是否启用 | 否 |
| `POST` | `/api/v1/auth/logout` | 退出当前会话 | 会话、CSRF |
| `POST` | `/api/v1/auth/email/verify` | 验证邮箱并设置密码 | 验证 Token |
| `POST` | `/api/v1/auth/password-reset/confirm` | 重设密码并撤销该账户的会话 | 重置 Token |
| `POST` | `/api/v1/auth/password-reset/request` | 请求密码重置邮件，可带 `next_path` | 否 |
| `GET` | `/api/v1/me` | 当前用户、角色与会话 CSRF Token | 会话 |
| `GET` | `/api/v1/account/export` | 导出本人业务数据 | 是 |
| `POST` | `/api/v1/account/delete-request` | 提交本人数据删除请求 | 是 |
| `GET` | `/api/v1/account/delete-request/{id}` | 查询删除进度 | 独立的 `X-Deletion-Token` 回执 |
| `GET/POST` | `/api/v1/feedback` | 查询及提交本人反馈 | 会话，写入需要 CSRF |
| `GET/PATCH` | `/api/v1/admin/*` | 源状态、岗位和证据审核、用户反馈、资源与审计 | 管理员会话，写入需要 CSRF 和处理原因 |
| `POST` | `/api/v1/events/official-application-click` | 已核验公开投递链接点击汇总 | 可匿名，同源写入及限频 |
| `GET/PATCH` | `/api/v1/profile` | 读取本人档案，修改须提供当前 `profile_version` | 会话、CSRF |
| `GET/POST` | `/api/v1/resumes` | 简历列表、粘贴文本并生成预览 | 会话、CSRF、所有权 |
| `POST` | `/api/v1/resumes/pdf` | 读取限定大小的 PDF 文件并生成预览 | 会话、CSRF |
| `GET/DELETE` | `/api/v1/resumes/{id}` | 读取预览或删除简历及派生数据 | 会话、CSRF、所有权 |
| `GET` | `/api/v1/resumes/{id}/file` | 下载本人原件 | 会话、CSRF、所有权 |
| `POST` | `/api/v1/resumes/{id}/confirm` | 用当前档案版本确认校对后的预览 | 会话、CSRF、所有权 |
| `GET/POST`、`DELETE` | `/api/v1/profile/skills`、`/api/v1/profile/skills/{id}` | 技能证据清单、增加自评、移除记录 | 会话、CSRF、所有权 |
| `GET` | `/api/v1/jobs` | 搜索与筛选岗位 | 可匿名 |
| `GET` | `/api/v1/jobs/{id}` | 岗位详情 | 按可见性 |

| `GET` | `/api/v1/jobs/{id}/history` | 岗位版本与变更记录 | 按可见性 |
| `GET` | `/api/v1/jobs/{id}/snapshots/{snapshot_id}` | 读取同一岗位的历史 JD | 按可见性 |
| `POST` | `/api/v1/job-imports` | 用户私有 JD/链接导入 | 会话、CSRF |
| `GET/POST` | `/api/v1/saved-searches` | 查询或保存本人筛选条件 | 会话、CSRF |
| `DELETE` | `/api/v1/saved-searches/{id}` | 删除本人筛选条件 | 会话、CSRF |
| `GET/POST` | `/api/v1/jobs/{id}/match` | 匹配分析及版本记录 | 会话、CSRF、岗位可见性 |
| `POST` | `/api/v1/research/runs` | 创建研究 | 是 |
| `GET` | `/api/v1/research/runs` | 研究任务历史列表 | 是 |
| `GET` | `/api/v1/research/runs/{id}` | 查询状态与报告 | 所有权 |
| `GET` | `/api/v1/research/runs/{id}/events` | SSE 实时/补读 | 所有权 |
| `POST` | `/api/v1/research/runs/{id}/cancel` | 请求取消 | 所有权 |
| `GET` | `/api/v1/skills` | 技能搜索与分类 | 可匿名/按许可 |
| `GET` | `/api/v1/skills/{id}` | 技能知识详情 | 可匿名/按许可 |
| `GET` | `/api/v1/jobs/{id}/skills` | JD 技能及前置知识 | 按可见性 |
| `GET` | `/api/v1/learning/plans` | 学习计划列表 | 是 |
| `POST` | `/api/v1/learning/plans` | 创建学习计划 | 是 |
| `GET/PATCH` | `/api/v1/learning/plans/{id}` | 查询/调整计划 | 所有权 |
| `PATCH` | `/api/v1/learning/items/{id}` | 更新任务进度 | 所有权 |
| `POST` | `/api/v1/learning/sessions` | 创建导师会话 | 是 |
| `GET` | `/api/v1/learning/sessions/{id}` | 学习会话详情 | 所有权 |
| `POST` | `/api/v1/learning/sessions/{id}/messages` | 学习问答与流式响应 | 所有权 |
| `POST` | `/api/v1/learning/practice/attempts` | 提交基础练习与保存反馈 | 是 |
| `GET` | `/api/v1/learning/progress` | 读取学习进度汇总 | 是 |
| `GET/POST` | `/api/v1/saved-jobs` | 查询/收藏职位 | 是 |
| `DELETE` | `/api/v1/saved-jobs/{job_id}` | 取消收藏 | 所有权 |
| `GET/POST` | `/api/v1/applications` | 查询/创建投递记录 | 是 |
| `GET/PATCH` | `/api/v1/applications/{id}` | 查询/更新投递记录 | 所有权 |
| `GET/POST` | `/api/v1/subscriptions` | 订阅列表/创建 | 是 |
| `GET` | `/api/v1/notifications` | 站内通知 | 是 |
| `PATCH` | `/api/v1/notifications/{id}` | 标记已读 | 所有权 |
| `DELETE` | `/api/v1/subscriptions/{id}` | 取消订阅 | 所有权 |
| `POST` | `/api/v1/feedback` | 用户反馈 | 是/部分匿名 |
| `GET` | `/api/v1/admin/sources` | 数据源状态 | 管理员 |
| `GET/PATCH` | `/api/v1/admin/feedback/{id}` | 查询/处理用户反馈 | 管理员 |
| `GET/POST` | `/api/v1/admin/learning/resources` | 管理学习资源 | 管理员 |
| `POST` | `/api/v1/admin/jobs/{id}/review` | 职位审核 | 管理员 |
| `GET` | `/health/live`, `/health/ready` | 服务健康 | 按部署策略 |

**API 契约**：Pydantic Schema 自动生成 OpenAPI，前端通过生成式 TypeScript Client 消费 DTO；详细请求/响应类型由后续 `docs/DATA_SCHEMA.md` 和 `docs/AGENT_DESIGN.md` 补充。

岗位列表和详情的 `saved` 字段由服务端根据已验证会话和当前可见岗位计算。访客返回 `false`。收藏写入沿用 `/api/v1/saved-jobs/{job_id}`。

投递创建与修改 DTO 的 `stage_notes` 保存按阶段组织的用户笔试知识点、面试问答、代码题及复盘。服务端在所有者检查和行锁后按阶段、字段合并补丁，并验证 `expected_version`。阶段切换和归档不清除笔记，原整体 `notes` 字段兼容已有数据。

`POST /api/v1/admin/job-verifications` 接收最多 20 个 `job_ids` 和 `mode=mark/check`。管理员会话、CSRF 和岗位可见性共同约束操作。检查模式最多并发 5 个 HTTPS 请求，复用固定 DNS 地址、重定向和超时限制。成功更新核验时间，失败保留旧核验时间并标记疑似失效。前端把全部岗位拆成批次并显示进度。

本机代理使用 Fake-IP 时，若系统 DNS 的所有结果都落入 `198.18.0.0/15`，通过固定 HTTPS 解析器取得公网 A 记录，再执行原有地址校验与固定 IP 连接。解析结果包含任一非公网地址时拒绝访问。[解析接口说明](https://developers.cloudflare.com/1.1.1.1/encryption/dns-over-https/make-api-requests/dns-json/)

### 11.2 统一响应与错误

普通成功：`{data: ..., meta: {request_id, next_cursor?}}`。分页列表以游标或页码明确实现；大结果不默认全量返回。

错误示例：

```json
{
  "error": {
    "code": "RESEARCH_QUOTA_EXCEEDED",
    "message": "今日研究额度已用完",
    "request_id": "req_abc123"
  }
}
```

约定状态码：`400` 参数不合法、`401` 未认证、`403` 禁止访问、`404` 不存在或隐藏、`409` 状态冲突/幂等键冲突、`422` 语义校验失败、`429` 配额或限流、`503` 上游不可用。

### 11.3 SSE 事件契约与断线恢复

复杂研究请求：

1. `POST /research/runs` 接受请求，事务中创建 `research_runs` 和任务投递记录，立即返回 `202 + run_id + status_url + events_url`。
2. Worker 启动运行，每个关键节点向 `run_events` 事务持久化事件（带 `seq`）；SSE Reader 读取**数据库事件源**，不可只消费易丢的进程内内存事件。
3. SSE 支持 `Last-Event-ID`（可使用 `seq`），断线后补读；后端重新校验当前用户对 `run_id` 的权限。
4. 心跳、空闲连接超时与代理缓冲配置必须明确；任务完成后事件包含最终状态与报告引用。

阶段 05 部署使用独立 `research-worker` 与 `scheduler`，队列为 `careeragent:research`。学习、采集和通知保留各自队列名，相关生产者与消费者随对应业务阶段接入。PostgreSQL 完成迁移和 Checkpoint 初始化后才启动研究 Worker。SSE 代理关闭缓冲，应用从 PostgreSQL 按序回放，等待期间不占用数据库连接。运行检查只在开发或测试环境通过显式配置开放。

OpenTelemetry 从 API 创建请求传播 trace context 至 Scheduler 与研究 Worker。恢复同一 Run 时沿用该上下文，步骤和模型调用在执行 Span 下关联。OTLP HTTP 导出由部署方可选配置，日志和 Span 不写入任务输入、档案和模型正文。

阶段 06 的正式研究沿用上述运行时。Graph Checkpoint 只存执行轮次与路由状态，数据库持久化已完成的任务产物。检索通过与岗位广场相同的可见性检查，分析基于固定快照。报告、证据关系和成功终态一起提交。模型规划可选，报告的岗位事实仍由现有快照生成并逐项校验。

阶段 07 的学习 API 复用岗位、研究报告和匹配的权限边界。技能图谱有独立的词典版本与有向无环先修图。计划与用户技能进度分开存储，单次编辑使用版本校验。只有开启匹配的自评和客观练习结果进入匹配证据，完成学习任务只是进度记录。

事件示例：

```text
id: 17
event: task_progress
data: {"run_id":"uuid","seq":17,"type":"task_progress","task_id":"analysis","message":"正在汇总技能要求","timestamp":"2026-10-28T06:30:00Z"}

```

事件类型建议：`run_queued`, `run_started`, `plan_created`, `task_started`, `task_progress`, `evidence_warning`, `task_completed`, `run_succeeded`, `run_failed`, `run_cancelled`, `run_budget_exceeded`。事件公开载荷只包含经过脱敏的摘要、ID 和链接，**不传输原始 Chain-of-Thought、密钥、完整简历**。

**队列一致性**：数据库事务中先登记 `run` 与 `enqueue_outbox`，事务提交后再由可靠派发器送入 Redis，避免“数据库成功但队列消息丢失”；Worker 根据 `run_id` 幂等启动并定期心跳。若简化首版实现，也必须有定时恢复扫描补投机制，不能只依赖单次非原子发布。

---

## 12. 异步 Worker、调度与可靠性

### 12.1 任务类别与队列

| 队列 | 示例任务 | 保障策略 |
|---|---|---|
| `ingestion` | 数据源同步、解析、快照、索引更新 | 按源限流、来源锁、错误隔离、幂等 |
| `research` | 多 Agent 研究、报告生成 | 用户并发上限、Checkpoint、预算和取消 |
| `learning` | 简历抽取、教学计划生成、资源更新 | 可重试解析、用户所有权与授权 |
| `notification` | 订阅规则匹配、站内通知、邮件（P1） | 去重键、批次限制、允许退订 |

### 12.2 恢复与失败策略

- **定时器单实例语义**：部署中只允许一个有效 Scheduler 或使用分布式锁，避免重复同步。
- **至少一次交付思维**：队列可能重试；所有产生写入副作用的 Handler 必须幂等，而不是假设任务只运行一次。
- **并发**：基于用户/队列/来源的并发上限；第三方限流触发退避，不无限重试。
- **取消**：用户发出取消请求 → Run 状态写入取消标记 → Worker 在安全检查点检测 → 持久化终态；不能声称瞬时杀死正在执行的外部请求。
- **模型故障**：可从短任务降级到数据库摘要/预存知识；复杂任务结束为清晰的 `failed` 或 `budget_exceeded`，保存已得到的安全证据。
- **重启恢复**：扫描超时心跳的 `running`，判断是否存在 Checkpoint 并安全重入；不可恢复的任务置 `failed` 并展示原因。
- **通知去重**：唯一 dedup key 阻止重复提醒；即使重试/服务恢复也不重复写通知。
- **存储清理**：定期清理过期上传暂存、失效会话、临时模型输出与过期运行事件；保留策略写入配置。

### 12.3 事务边界与一致性

- 职位版本、快照元数据和变更事件尽量在同一数据库事务中更新，原始对象写入使用暂存→校验→提交引用机制。
- 研究报告落库与 Run 完成状态事务化；前端不要因收到 `run_succeeded` 事件就认为报告一定可从尚未提交的事务读取。
- 账单/配额使用原子计数/预留与结算，异常回滚或释放额度；防止并发超额和重复扣减。

---

## 13. 多用户认证、隐私与 Agent 安全

### 13.1 身份与访问控制

- 先验证邮箱，再设置密码。密码使用 Argon2id。验证与重置令牌分别在 24 小时、30 分钟后过期，使用后失效。数据库保存令牌摘要，并对邮件请求和登录实施频率限制。
- 使用同站 `HttpOnly` 和 `SameSite=Lax` Cookie。HTTPS 环境启用 `Secure` 和 `__Host-` 前缀。浏览器更改状态时校验 `Origin`。档案读写和退出还需在 `X-CSRF-Token` 传入登录或 `/me` 返回的会话令牌，以保证操作对应当前浏览器账户。私有响应禁用缓存。
- 邮件链接的片段承载一次性令牌，前端读取后清除片段。可携带的返回目标限于工作区路由。事务提交后通过 SMTP 发送邮件，开发环境用 Mailpit 接收。
- **后端强制所有权校验**：上传文件、研究 run、SSE、学习计划、投递与通知均必须以认证用户上下文查询；不能只根据用户提交的 `user_id`。
- 管理员 RBAC、操作审计；默认不允许直接浏览用户原始简历或学习聊天。
- 本地开发可用 `DEV_ADMIN_PASSWORD` 启用 `admin` 登录。服务端验证环境和回环站点配置，并禁止在禁用该功能的环境复用本地管理员会话。
- 公开职位内容和用户私有导入分库域/可见性字段，所有检索工具都必须执行权限过滤。

### 13.2 文件与 URL 安全

- 上传：限制文件类型/扩展名/MIME、体积，检查文件签名，禁止不必要的宏/脚本执行，沙箱或隔离解析危险格式；对象键不可猜测。
- 文件下载：短期签名 URL 或后端授权代理；不得把存储桶变成公开读。
- URL 导入：阻止 SSRF，校验域名/IP/跳转，拒绝 `file://`/私网地址/云元数据等；限制内容大小和超时。
- 内容审查：外部 JD 和学习网页作为不可信数据，不将页面文字拼接成高优先级系统提示词。

### 13.3 Agent 工具安全与外部行为

- Tool Registry 每个工具定义 `input_schema, output_schema, allowed_roles, required_scopes, timeout, rate_limit, risk_level`。
- 数据库查询工具不能接受任意原始 SQL 文本；优先提供受控 `job_search`, `job_get`, `skill_get`, `profile_read_self` 等领域函数。
- Tool 运行时始终注入可信 `user_context`，后端强制所有权，不相信 LLM 自行提供的 user ID。
- 外部招聘网站、技能教程和用户文本可能包含 Prompt Injection；限制 tool allowlist、隔离不可信资料、验证输出。
- 发送简历、邮件、提交申请等高风险动作只能产生草稿，P2 加独立人类审批步骤，禁止默认自动执行。
- LLM 日志和 Trace 脱敏，模型供应商调用仅传入用户已授权的最少个人信息。

### 13.4 数据保护与用户生命周期

- 明确第三方模型提供者、上传文件用途、数据保存期限和删除方式；让用户选择不使用外部 AI 处理简历时的手动路线。
- 删除申请需清理私有数据、对象文件、向量索引/缓存中的派生数据，并说明备份的延迟清除周期。
- 重要数据传输 TLS，数据库/对象存储遵循最小授权，密钥放安全环境变量或 Secret Manager，不上传仓库。
- 对中国境内用户公开运营前，应独立核实隐私政策、招聘信息使用许可、网站备案等适用要求；此文档不是法律合规结论。

---

## 14. 模型网关与成本管理

2026-12-03：控制台推荐指数由领域服务 `services/recommendations.py` 确定性计算，不调用收费模型，不保存虚构企业评级。输入来自同一用户的可见岗位集合、当前授权技能证据及来源/核验事实；`available_weight` 表达缺失维度。前端 ToastStack 在 API 写入响应后提示结果，不将202当成任务完成；详见 UI_REFRESH.md。

PDF 简历增强使用独立的默认 30 秒模型请求窗口及最多 4,200 输出 Token，不改变研究规划的默认超时或已有用户/全局预算。格式归一仅发生在模型边界；经历/学校等有效字段按原文独立核验。部分字段拒绝时保留本地预览与其余有效结果，以 `discarded_fields` 告知用户，不绕过来源验证。带日期的本地经历提取是模型故障时的可核验兜底。

- **Provider Adapter**：统一 `chat`, `structured_output`, `embedding`, `rerank` 接口；记录 provider/model/version，支持配置化切换。
- **按任务选模型**：普通匹配不必调用大模型；结构化抽取选低成本可控模型，复杂研究/学习按需使用更强模型。
- **费用核算**：记录 Tokens、工具请求次数、供应商报价版本/币种、估计费用和最终费用；面板显示“估计”而不是假装精确账单。
- **预算约束**：每用户每日研究次数/Token 额度、每任务最大步骤、工具调用次数、最大并发、全局每日预算。服务端强制而不依赖 Prompt 自觉。
- **缓存**：公开职位同版本解析、通用技能卡与检索结果可缓存；含个人信息的回答谨慎缓存并按用户隔离。
- **降级**：模型失败可返回结构化职位、学习资料与部分已核实信息；核心普通搜索永远不依赖在线 LLM 才可用。
- **密钥管理**：供应商 API Key 只在服务端，分环境配置并定期轮换。

---

## 15. 观测、运营与质量门禁

### 15.1 必需日志/指标

- REST：请求量、错误率、P50/P95 延迟、数据库慢查询、缓存命中率。
- Queue：排队时长、积压、重试、失败与死信记录、Worker 心跳。
- Agent：研究总时长、完成/失败/超预算状态、工具调用数、模型成本、Checkpoint 恢复次数。
- 数据：各来源成功率、最后同步时间、过期职位占比、用户纠错处理时长。
- 学习：创建计划量、任务完成量、资源失效反馈、教学会话异常。
- 安全：认证失败、限流触发、越权阻止、上传异常、外部链接拒绝。

日志与 Trace 只存可审计的执行事实/摘要，不保存原始私密模型思考过程；敏感数据可作脱敏或哈希处理。

### 15.2 产品质量与工程测试

| 层级 | 重点 |
|---|---|
| 单元测试 | 岗位去重、状态机、规则匹配、技能图拓扑排序、费用计算 |
| 集成测试 | ORM/迁移、官方 Connector Fixture、对象存储、Redis 队列、模型 Mock |
| API/契约测试 | OpenAPI、身份认证、私有资源越权、幂等、SSE 断线与事件重放 |
| Agent 工作流测试 | Planner 无效 DAG、Observer 发现证据缺失、模型超时、预算触顶、恢复失败 |
| UI/E2E 测试 | 搜索→收藏→研究→学习计划→投递阶段→订阅通知 |
| 运营与安全走查 | 文件上传、SSRF、Prompt Injection、数据删除、备份恢复 |

**质量门禁**：CI 必须运行代码静态检查、测试、权限校验和关键端到端业务场景；发布流程需包含迁移验证、部署烟测和回滚预案。

### 15.3 CI/CD

**工程规范**：以 OpenAPI 生成前端类型，以 Alembic 管理 Schema Migration，以 Structured Logging / OpenTelemetry 关联 `request_id`、`run_id` 和 `task_id`，通过 Contract Tests 验证 API 兼容性。Prompt、模型标识、技能词典和 Connector 规则均执行版本管理，便于问题定位与回滚。

GitHub Actions 建议流水线：

1. `backend`: Ruff 格式/检查、pytest（不依赖真实收费模型）、Alembic 迁移检查。
2. `frontend`: TypeScript 类型检查、Lint、Vitest、构建。
3. `e2e`: 使用临时数据库与 Mock 数据运行关键 Playwright 场景。
4. `security`: 依赖漏洞/秘钥误提交检查、基础容器扫描。
5. `release`: 构建带版本标签镜像、数据库迁移（先验证/备份）、滚动/可回滚部署、烟测。

自动部署应区分 `development`、`staging` 与 `production`；禁止将生产真实用户数据复制到测试环境。

发布前的 `app.release_check` 核对依赖、数据库迁移版本和 Checkpoint Schema。备份演练使用 PostgreSQL 逻辑备份和专用 S3 桶的对象清单。S3 恢复会先校验内容哈希，再向独立空桶写入。运行步骤与阶段验收分别见 [部署与恢复](DEPLOYMENT.md) 和 [全量验收](ACCEPTANCE.md)。

---

## 16. 发布方式、配置与扩容路径

### 16.1 本地 Docker Compose 最小服务

- `web`（静态资源或本地 Vite）
- `api`（FastAPI）
- `worker`（异步队列；根据需要多进程）
- `scheduler`（单实例）
- `postgres`（已安装 pgvector）
- `redis`
- `object-storage`（本地开发 MinIO 或挂载的私有文件服务）
- `mailpit`（`mail-test` profile 下的本地 SMTP 与收件箱）
- `reverse-proxy`（生产开启 HTTPS，开发可简化）

### 16.2 环境变量示例（只列名称，不放真实凭据）

```dotenv
APP_ENV=development
PUBLIC_BASE_URL=http://127.0.0.1:5173
DATABASE_URL=postgresql+psycopg://user:password@postgres:5432/careeragent
REDIS_URL=redis://redis:6379/0
OBJECT_STORAGE_ENDPOINT=http://object-storage:9000
OBJECT_STORAGE_BUCKET=careeragent-private
OBJECT_STORAGE_ACCESS_KEY=CHANGE_ME
OBJECT_STORAGE_SECRET_KEY=CHANGE_ME
AUTH_SESSION_HOURS=168
EMAIL_FROM=noreply@example.test
SMTP_HOST=127.0.0.1
SMTP_PORT=11025
SMTP_SECURITY=none
SMTP_USER=
SMTP_PASSWORD=
COMPOSE_SMTP_HOST=mailpit
COMPOSE_SMTP_PORT=1025
LLM_PROVIDER=provider_name
LLM_CHAT_MODEL=provider_model_identifier
LLM_EMBED_MODEL=provider_embedding_identifier
LLM_API_KEY=CHANGE_ME
RESEARCH_MAX_STEPS=24
RESEARCH_MAX_REPLANS=2
RESEARCH_MAX_CONCURRENT_PER_USER=1
RESEARCH_DAILY_LIMIT_PER_USER=3
GLOBAL_DAILY_COST_LIMIT_USD=20
CORS_ALLOWED_ORIGINS=http://localhost:5173
```

**配置约定**：示例参数为本地开发配置模板；生产环境通过 Secret Manager 或部署环境注入凭据，模型配额、SMTP 与域名按部署环境分别配置。

### 16.3 分阶段扩容（按指标触发）

1. 初期：单机 Docker Compose，分离 API 和 Agent Worker；后台同步限制并发。
2. Agent 延迟高：增加 `research` Worker，单独限制大模型并发与费用。
3. 搜索成本高：先优化索引、查询、缓存，必要时引入专门的中文搜索服务，不重写域服务接口。
4. 招聘 Connector 多：独立扩容 ingestion 队列，增加来源级调度与限流。
5. 用户增长：使用托管数据库/对象存储、负载均衡、集中监控、备份与恢复演练；只有出现明确瓶颈再考虑微服务或 Kubernetes。

---

## 17. P0 功能到模块映射

| PRD 功能组 | 主要模块 | 关键验收 |
|---|---|---|
| FR-01～02 账户/简历 | Auth/Profile/Resume Pipeline | 登录与用户隔离、PDF 解析、数据删除 |
| FR-03～04 招聘来源/治理 | Connector + Ingestion + Evidence | 真实源、幂等导入、快照、核验状态 |
| FR-05～07 检索/匹配 | Job + Retrieval + Matching | 结构化过滤、Hybrid RAG、三态资格、解释 |
| FR-08～09 AI 研究 | Research Service + LangGraph + Run Events | 研究计划、来源报告、异步 SSE、取消与恢复 |
| FR-10～14 学习中心 | Skill Taxonomy + Graph + Learning Agent | 从 JD 生成知识图/计划/练习、进度保存 |
| FR-15～16 投递/订阅 | Application + Notification + Scheduler | 收藏、状态跟踪、变化检测、站内提醒去重 |
| FR-17 管理后台 | Admin + Source Registry + Audit | 纠错、数据源异常处理、审计 |
| FR-18～19 服务/运营 | Security + Quota + Monitoring + Analytics | 越权防护、失败兜底、产品事件、备份恢复 |
| FR-20～23 增强扩展 | Trend/Memory/MCP/External Actions | P1/P2，不能阻塞 P0 |

**P0 完成定义**：功能不是“接口返回 200”就算完成，必须通过 `docs/PRD.md` AT-01～AT-18 的端到端验收，并能在新环境通过迁移、启动命令与可控环境变量复现。

---

## 18. 生产服务质量与保障机制

| 质量维度 | 目标能力 | 实现机制 |
|---|---|---|
| 招聘数据接入 | 稳定覆盖已获授权的岗位来源 | Source Registry、Connector、分源采集策略与运营审核 |
| 数据时效性 | 提供可解释的职位开放状态与变更历史 | 核验时间、不可变快照、Version Diff、Change Event |
| 研究可信性 | 核实职位事实与研究结论的证据关联 | Evidence Store、Observer、Structured Output Validation |
| 学习路径合理性 | 依据岗位要求及先修关系推荐学习任务 | Skill Taxonomy、Prerequisite DAG、人工修订与资源审查 |
| 个人数据保护 | 实现账户间隔离与敏感文件权限控制 | RBAC、Ownership Check、最小上下文、加密与访问审计 |
| 模型成本治理 | 维持可预测的运行费用 | Token Metering、用户配额、全局预算、缓存与模型分级 |
| 长任务可靠性 | 实现研究执行持久化与恢复 | ResearchRun、LangGraph Checkpointer、Run Events、Recovery Scan |
| 异步一致性 | 实现可重试且幂等的任务处理 | Transactional Outbox、Unique Constraints、Idempotency Keys |
| 知识资源治理 | 保持资料链接有效及内容使用合规 | 授权元数据、资源检测、反馈与下架流程 |
| 持续交付 | 支撑小步发布与快速故障定位 | CI/CD、Migration Check、Release Smoke Test、Observability |

---

## 19. 官方技术参考与后续设计衔接

> 参考地址用于核实技术 API 与架构能力，具体生产版本应通过 lockfile 和实际集成测试确认。以下不构成第三方数据转载/抓取许可。

- [LangGraph Persistence — Checkpointer / Store](https://docs.langchain.com/oss/python/langgraph/persistence)
- [LangGraph Streaming / Event Streaming](https://docs.langchain.com/oss/python/langgraph/streaming)
- [pgvector 官方仓库](https://github.com/pgvector/pgvector)
- [Greenhouse Job Board API](https://docs.greenhouse.io/job-board.html)
- [Lever Postings API](https://github.com/lever/postings-api)
- [Ashby Job Postings API](https://developers.ashbyhq.com/docs/public-job-posting-api)
- [OWASP GenAI Security Project](https://owasp.org/www-project-top-10-for-large-language-model-applications/)

**后续精确定义建议**：

- `docs/AGENT_DESIGN.md`：Graph State、节点 Schema、Tool Registry 契约、预算/恢复策略。
- `docs/DATA_SCHEMA.md`：完整 DDL、唯一约束、索引、表级权限与数据删除。
- `docs/PLAN.md`：实现依赖顺序、Codex 任务分工和 P0 验收清单。
- 根目录 `AGENTS.md`：Codex 开发约束、代码规范、文档读取顺序及必要质量门禁。

> **架构原则**：以领域服务保障稳定的求职业务流程，以 LangGraph 提供复杂研究与学习智能能力，并通过可靠数据、可观测性与持续交付形成生产闭环。

## 校招目录边界补充（2026-12-03）

2026-12-04增加会话范围内的公司统计：JobPage.company_facets返回name/count，由Repository复用visible_jobs和is_listed及三类招聘枚举分组统计，与本次关键词/公司/城市筛选独立；Service装入DTO，前端只从该结果生成带数量的公司选项和官方校园入口，无静态名单兜底。只读聚合不新增存储、迁移或环境变量，遵守原可信会话及共享权限。补采与空公司判定记录见COMPANY_CATALOGUE.md。

官方CLI默认只接收带RecruitmentContext的校招记录，在任何写入前验证整批分类上下文。API继续通过原Job Service保存快照，官方项目证据独立存入fetch_metadata及JobEvidence，不把映射说明伪装成JD原文。招聘类别查询使用结构化枚举和精确匹配；退出目录记录从列表及薪资参考集中排除，所有权和共享快照边界保持。旧采集入口转向校招专用采集器，不合并既有社招JSON。详细映射见CAMPUS_CATALOGUE.md。

2026-12-04增加管理员受控维护服务catalogue_cleanup，实际删除已审查的未知类别目录项；普通API无批量清理能力。关系事务和对象存储使用root私有、原子落盘的清单衔接，审计operation_id识别提交结果并支持重试。检查真实外键及研究/学习JSON，必要历史快照转为删除标记，只保留引用摘录和用户历史。维护时暂停原活动写入服务、持有同步与备份锁，先成对备份。新增小米、网易、阿里校园映射共用原DTO和导入服务，无迁移、依赖或环境变量变更。
