# CareerAgent — Codex Repository Instructions

## 1. 项目目标

CareerAgent 是面向计算机求职者的 AI 求职情报与岗位学习平台。实现可公开部署、支持多用户隔离的岗位广场、AI 求职研究、岗位学习中心、投递管理与个人中心。优先保障真实招聘数据、可解释匹配、可追溯证据和完整业务闭环。

## 2. 规范文档与阅读顺序

1. `docs/PRD.md`：用户场景、功能优先级、验收要求；业务需求的规范来源。
2. `docs/ARCHITECTURE.md`：系统分层、技术选型、模块边界、接口、数据生命周期与运行策略。
3. `docs/DATA_SCHEMA.md`：创建后作为实体关系、DDL、迁移与数据权限的规范来源。
4. `docs/AGENT_DESIGN.md`：创建后作为 LangGraph State、节点、工具 Schema、执行预算与恢复策略的规范来源。
5. `docs/PLAN.md`：创建后作为依赖顺序、实施任务与验收清单的规范来源。

以上文件尚未创建时，依据已有规范实现，不虚构文档内容。任务包含需求变更时，先明确受影响的文档与模块，再同步更新规范。

## 3. 架构与技术约束

- 前端：Vue 3 + TypeScript + Vite + Tailwind CSS + Naive UI；ECharts 用于统计可视化，Vue Flow 用于技能依赖图。
- 后端：Python + FastAPI + Pydantic v2 + SQLAlchemy 2.x + Alembic。
- Agent：LangGraph；通过结构化 State、Node、Tool Schema 和 Checkpointer 实现复杂研究流程。
- 数据：PostgreSQL + pgvector；使用 Redis + arq 执行异步任务和队列调度；S3 兼容对象存储保存私有文件与职位快照。
- 运行：FastAPI API、Research/Ingestion/Learning Worker、Scheduler 分离部署，单一代码仓库按 Domain/Service/Repository 层次组织。
- 接口：统一 `/api/v1` 路径、JSON `snake_case` 字段，Pydantic Schema/OpenAPI 作为前后端契约。
- 时间与标识：业务对象使用 UUID；持久时间使用 UTC `timestamptz`；使用 `request_id`、`run_id`、`task_id` 做跨组件追踪。
- Agent 工具只通过 Tool Registry 调用受控领域接口；权限、配额、幂等和资源归属在服务端强制校验。

## 4. 开发工作流

1. 阅读相关规范，标明本次需求覆盖的 FR ID 和模块。
2. 实现服务或数据模型时同步维护类型定义、数据库迁移、环境变量模板和接口契约。
3. 对非结构化文本采用结构化 LLM 输出与 Pydantic 校验；长任务生成持久 `run_id`，通过异步 Worker 执行并向 `run_events` 写入可续读事件。
4. 先实现可核验的数据与业务路径，再接入 Agent 节点；Agent 与领域服务必须共享统一 DTO 和权限模型。
5. 为代码变更补充单元测试、集成测试、必要的 API/E2E 测试及错误路径测试。
6. 提交前运行现有可用的 lint、类型检查、测试和构建命令；在交付说明中准确记录已运行、通过、未运行的验证项。

## 5. 核心质量要求

- 职位真实性：招聘事实必须关联 `source_url`、`snapshot_id` 与核验时间；`posted_at`、`first_seen_at` 和 `last_verified_at` 分开存储。
- 数据访问：所有用户私有简历、研究报告、学习记录、投递记录和对象存储文件均以可信服务端会话实施所有权校验。
- 数据归类：原始招聘要求、模型推断与学习建议按不同来源类型存储与展示；用户私有导入默认只对本人可见。
- 安全：外部网页/JD/学习资料作为不可信输入；防止 Prompt Injection、SSRF、密钥泄露和工具越权；外部高风险动作需要用户审批。
- 异步可靠性：考虑任务重试、幂等、超时、取消、Checkpoint、运行状态恢复、SSE 断线续读及通知去重。
- 数据隐私：简历解析、LLM 上下文、日志和 Trace 仅使用任务所需的最小个人信息；支持用户数据访问和删除流程。
- 产品完整性：公开页面使用真实公开数据；开发 Fixture/Mock 仅用于测试或明确标记的演示环境。

## 6. 代码规范

- Python 采用类型注解、Ruff、pytest；前端采用 TypeScript 严格模式、ESLint、Vitest、Playwright。
- API Controller 保持轻量；业务规则放入 Service/Domain；数据库访问放入 Repository；Worker 调用 Service/Agent Engine。
- Prompt、Connector 映射规则、技能分类词典和模型配置应版本化管理；禁止在代码中硬编码 API Key 或生产环境凭据。
- 禁止为了通过测试而修改验收条件、跳过权限校验、虚构招聘来源或生成伪造的运行指标。

## 7. Git Commit 规范

项目采用 **Conventional Commits 1.0.0**。

### 7.1 提交格式

`<type>(<scope>): <description>`

- `type` 使用英文小写。
- `scope` 使用英文小写，表示修改的模块，可选；省略时使用 `<type>: <description>`。
- `description` 使用简体中文，简洁、准确地描述变更。
- 不使用 `update`、`misc` 等含义不明确的提交描述。

### 7.2 允许的提交类型

- `feat`：新增功能
- `fix`：修复缺陷
- `docs`：文档更新
- `refactor`：代码重构
- `perf`：性能优化
- `test`：测试代码
- `style`：代码格式调整
- `chore`：日常维护
- `build`：构建及依赖变更
- `ci`：持续集成相关修改
- `revert`：回滚提交

### 7.3 提交原则

- 每个 Commit 对应一个独立、完整的逻辑变更。
- 不混合无关功能、重构和 Bug 修复。
- 提交前检查修改内容，并运行相关测试。
- 不提交 API Key、密码、`.env` 等敏感信息。
- 重大修改应在提交正文中解释原因和影响。
- 不擅自执行 `git push`、强制推送或破坏性 Git 操作。

### 7.4 提交示例

- `feat(agent): 新增任务规划工作流`
- `feat(rag): 实现岗位信息向量检索`
- `fix(search): 修复招聘数据重复抓取问题`
- `refactor(llm): 统一大模型接口封装`
- `test(agent): 添加工具调用单元测试`

### 7.5 Agent 开发要求

完成开发任务后：

1. 检查代码变更。
2. 运行相关测试或静态检查。
3. 汇总已完成的功能。
4. 生成符合本规范的 Commit Message。
5. 仅在获得授权的情况下执行 Git 提交。

## 8. 交付完成条件

每个功能交付应具备：可运行实现、必要的 Schema/迁移、接口说明、错误处理、测试、部署配置影响说明，以及与 `docs/PRD.md` 相应 FR/AT 的验收结果。
