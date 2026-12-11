# CareerAgent · 数据库与持久化模型设计

2026-12-11 增量（FR-05/07/08/09/18/23）：`0013` 迁移为 Profile 增加 `collaborative_recommendations boolean NOT NULL DEFAULT false` 与交互查询索引。协同推荐复用 saved_jobs/applications，不新增浏览追踪或跨用户持久模型；仅活跃、已授权用户与允许共享的岗位参与，请求内计算，撤回授权或删除后下一请求即停止参与。团队消息、模型/工具结果和在线材料复用本人 `research_tasks.result_summary` 与报告 JSON；在线来源带 URL、获取时间、内容哈希和截断摘录，与既有岗位 snapshot/evidence 分开。导出、删除和访问继续沿用 run/user 归属，不写公开日志。详细约束见[批准设计](superpowers/specs/2026-12-11-autonomous-agents-mcp-recommendation-design.md)。

> **Data Schema Specification**  
> 状态：实施规范｜更新：2026-10-29  
> 规范路径：`docs/DATA_SCHEMA.md`  
> 上游规范：[`PRD.md`](./PRD.md) · [`ARCHITECTURE.md`](./ARCHITECTURE.md) · [`AGENT_DESIGN.md`](./AGENT_DESIGN.md)  
> 技术基线：PostgreSQL + pgvector + SQLAlchemy 2.x + Alembic；Redis 与 S3 兼容对象存储辅助运行

## 0. 设计目标与通用约定

本文件是 **PostgreSQL 业务 Schema、实体关系、约束、索引、数据库迁移和数据权限**的规范来源。字段定义以本文为准；Pydantic/OpenAPI DTO 根据业务语义裁剪，不将数据库实体直接暴露给客户端。

| 类别 | 统一约定 |
|---|---|
| 标识 | 主键 `id UUID PRIMARY KEY DEFAULT gen_random_uuid()`；所有外部输入 ID 必须校验授权 |
| 时间 | `created_at`, `updated_at` 使用 `timestamptz NOT NULL DEFAULT now()`；API 使用 UTC ISO 8601 |
| 命名 | 表/列使用 `snake_case`；中间关联表使用明确关联名 |
| 事务 | SQLAlchemy Unit of Work；重要写入使用一个数据库事务，非数据库副作用由 Outbox 协调 |
| 枚举 | PostgreSQL `CHECK` 或迁移管理的 enum；以下状态字符串为规范取值 |
| 隐私 | 私有表显式 `user_id`；公共资源与用户私有资源通过后端可见性策略隔离 |
| 原始内容 | 上传文件、JD 原文和不可变快照存对象存储；数据库只保存对象键、校验和与必要的授权摘要 |
| 关联删除 | 用户私有数据删除采用可审计任务；公共岗位与证据不因用户注销而被级联删除 |
| 金额与额度 | 成本使用 `numeric(18,8)` + 币种；Token/配额使用整数或 `bigint`，禁止浮点累计计费 |
| JSON | 稀疏来源字段和结构化模型输出可使用 `jsonb`；可检索/可约束的核心业务字段应有独立列 |

标准附加列：除注明外，实体表含 `id, created_at, updated_at`，审计/事件/不可变快照表只需 `id, created_at`。下表省略这些通用列。所有实体数据库迁移必须有升级与回滚说明。

### 0.1 推荐扩展与数据库命名空间

```sql
CREATE EXTENSION IF NOT EXISTS pgcrypto;   -- gen_random_uuid()
CREATE EXTENSION IF NOT EXISTS pg_trgm;   -- 中文/英文关键词的补充检索
CREATE EXTENSION IF NOT EXISTS vector;    -- pgvector
CREATE EXTENSION IF NOT EXISTS citext;    -- 邮箱大小写不敏感唯一性
```

业务表位于 `public` Schema；LangGraph Checkpointer 使用其官方包维护的持久化表（建议独立 Schema 或专用管理策略），**不得通过 Alembic 修改官方 Checkpoint 内部结构**。迁移执行应由独立管理命令负责。

### 0.2 核心关系总览

```mermaid
flowchart LR
    U[users] --> P[profiles]
    U --> R[resumes]
    U --> RU[research_runs]
    U --> LP[learning_plans]
    U --> APP[applications]
    SRC[job_sources] --> J[jobs]
    J --> SNAP[job_snapshots]
    SNAP --> E[job_evidence]
    J --> JS[job_skill_requirements]
    SK[skills] --> JS
    SK --> PRE[skill_prerequisites]
    SK --> RES[learning_resources / skill_resources]
    RU --> RT[research_tasks]
    RU --> RE[run_events]
    RU --> REP[research_reports]
    REP --> CL[report_claims]
    CL --> CE[claim_evidence]
    E --> CE
    LP --> ITEM[learning_plan_items]
    SK --> ITEM
    J --> APP
    J --> CHANGE[job_change_events]
    CHANGE --> NOTI[notifications]
    U --> NOTI
```

## 1. 账户与个人档案域（FR-01～FR-02）

2026-12-03：推荐指数为计算型响应，不新增持久字段。`JobSummary.recommendation` 与 `JobDetail.recommendation` 是可选对象，维度分数可空，保留依据、权重和已知维度权重覆盖率；使用可信会话按既有可见性策略读取薪资参考集和本人允许匹配的技能。具体公式与版本见 UI_REFRESH.md，不缓存跨用户结果。

| 表 | 关键字段（除通用列） | 约束/说明 |
|---|---|---|
| `users` | `username citext?`, `email citext?`, `password_hash text`, `role varchar(24)`, `status varchar(24)`, `email_verified_at timestamptz?`, `last_login_at timestamptz?`, `deleted_at timestamptz?` | `username UNIQUE`、`email UNIQUE`，至少有一个身份字段；角色 `user/admin`；状态 `active/disabled/deletion_pending`；密码 Argon2id |
| `registration_grants` | `token_hash text UNIQUE`, `expires_at timestamptz`, `used_at timestamptz?` | 口令验证后签发的 10 分钟一次性注册凭证，仅存摘要；事务行锁保护消费，按过期时间索引与清理，不含口令原文 |
| `auth_sessions` | `user_id UUID FK`, `session_token_hash text`, `expires_at timestamptz`, `revoked_at timestamptz?`, `last_seen_at timestamptz?`, `user_agent_hash text?` | 仅存 Token 摘要；Token 摘要唯一；索引 `(user_id, expires_at)` |
| `auth_action_tokens` | `user_id UUID FK`, `purpose varchar(32)`, `token_hash text`, `expires_at timestamptz`, `used_at timestamptz?` | 验证/重置 Token 不存明文；`purpose=email_verify/password_reset` |
| `profiles` | `user_id UUID FK`, `display_name text?`, `school text?`, `education_level text?`, `major text?`, `graduation_year int?`, `preferred_locations jsonb`, `target_categories jsonb`, `target_recruitment_type text?`, `experiences jsonb`, `experience_summary text?`, `skills_in_matching boolean`, `profile_version int` | `user_id UNIQUE`；仅用户本人有读写权；用户资料更新使版本递增；`experiences` 保存有序的类型、机构或项目名、职责、时段和成果，按结构化 Schema 校验 |
| `resumes` | `user_id UUID FK`, `file_object_key text?`, `file_sha256 char(64)?`, `file_name text?`, `mime_type text?`, `file_size_bytes bigint?`, `raw_text_object_key text?`, `parsed_content jsonb?`, `parse_status varchar(24)`, `confirmed_at timestamptz?`, `is_active boolean`, `version int` | 文件仅私有；解析结果待用户确认；无文件时可使用粘贴文本 |
| `profile_skills` | `user_id UUID FK`, `skill_id UUID FK`, `evidence_type varchar(32)`, `proficiency varchar(24)?`, `source_resume_id UUID?`, `evidence_note text?`, `allow_matching boolean`, `verified_at timestamptz?` | 证据分级 `self_reported/resume_supported/practice_completed/externally_verified`；按来源唯一性约束防重复 |
| `consent_records` | `user_id UUID FK`, `consent_type varchar(64)`, `version varchar(32)`, `granted boolean`, `recorded_at timestamptz`, `withdrawn_at timestamptz?`, `context jsonb` | 每次授权/撤回新增记录；第三方 AI 简历处理需有有效授权 |
| `auth_rate_limits` | `action varchar(32)`, `subject_hash varchar(64)`, `expires_at timestamptz`, `attempts int` | 复合主键 `(action, subject_hash)`，按过期时间索引；注册、登录和重置共用服务端限频存储 |
| `user_deletion_requests` | `user_id UUID FK`, `status varchar(24)`, `requested_at timestamptz`, `completed_at timestamptz?`, `error_code text?`, `result_summary jsonb?` | `requested/in_progress/completed/failed`；跟踪派生数据与文件清理 |

**授权模型**：Cookie 会话对应 `auth_sessions`；应用层以服务端识别的 `user_id` 限定私有查询。`profile_skills` 与学习进度的证据来源不同，不得直接将 `learning_plan_items.status=completed` 等价为岗位技能通过。

`0010_username_registration` 增加用户名及注册凭证表，将旧邮箱改为可空，保留旧用户 UUID、邮箱和所有归属关系。新注册创建用户名账号、Argon2id 密码摘要及初始档案，不伪造邮箱或邮箱验证时间。旧邮箱账号仍须有真实的邮箱验证时间才能登录；之前已签发的验证/重置链接仍按原规则消费。若存在无邮箱的新账号，禁止直接降级删除用户名列；代码回滚保留兼容 Schema。档案每次有效变更递增 `profile_version`。修改第三方简历处理授权会追加 `external_resume_processing` 记录，撤回时同时记录上一条授权的撤回时间。档案的 `skills_in_matching` 独立保存。

阶段 04 的 `resumes` 按用户与文件摘要去重，原始 PDF 或文本存入私有桶，`parsed_content` 保存可校对预览。`profiles.resume_field_sources` 记录仍由简历提供的字段，手工改写后撤销该字段的简历归属。`profile_skills` 用版本化词典归一的 `skill_key` 存证据，完整技能图在后续阶段接入。删除先将记录设为 `deleting` 并撤回派生内容，再删对象，失败可重试。匹配记录以 `(user_id, job_id, profile_version, snapshot_id, model_version)` 为唯一版本键。

PDF 版式修复不新增迁移：`ResearchTask.result_summary` 可额外保存 `discarded_fields: list[str]`，仅为被拒绝模型字段名；`GET /api/v1/resumes/{id}` 同名可选列表用于用户提示，不含模型原文。重新解析旧草稿时重建本地预览；已确认档案仍须用户明确操作才可变更。

`0012_profile_resume`（2026-12-02，FR-02）增加 profiles 可空 text 字段：`phone`、`contact_email`、`current_location`、`github_url`、`gitee_url`、`education_background`、`professional_skills`、`academic_achievements`、`awards`、`self_evaluation`。复用 `display_name` 和 `experiences` 存姓名及项目/实习。`target_recruitment_types jsonb NOT NULL DEFAULT []` 支持多选，迁移将旧单值转换为列表；保留旧 `target_recruitment_type`，服务保存时同步为列表第一项或空。`resumes.parse_run_id UUID?` 外键关联 research_runs，ON DELETE SET NULL。模型预览不复制进研究任务/事件，research_input 只保存 resume_id。简历确认、版本冲突、来源跟踪、删除派生字段及手工修改保留规则覆盖新增字段。回滚代码可保留兼容 Schema；降级此迁移会删除新增字段，正式数据回滚应优先切旧 release。

## 2. 招聘来源与岗位域（FR-03～FR-06、FR-16）

2026-12-02：`0011_member_jobs` 增加 `jobs.shared_with_members boolean NOT NULL DEFAULT false` 与 `member_shared_from_version integer?`。只有登录会话可读取明确共享且未下架/屏蔽的岗位，并限制 JD 历史、旧快照、变更记录和研究材料不能早于获准共享的版本。匿名仍遵守原公开来源许可规则。个人导入默认不共享。可信管理员采集 CLI 使用独立 `official-link:` 去重空间并设置此标志、记录审计，历史官方岗位通过精确来源、标题、企业和正文 SHA-256 清单迁移共享，保留原岗位 ID、所有者和快照。普通导入遇到旧共享映射时另建个人副本，不能更新共享内容。管理员修改用户使用 `users.updated_at` 做乐观并发控制，事务 advisory lock 串行化角色变更，成功后撤销目标会话；无需新增用户管理表。

| 表 | 关键字段（除通用列） | 约束/说明 |
|---|---|---|
| `companies` | `canonical_name text`, `aliases jsonb`, `website_url text?`, `industry text?`, `status varchar(20)` | 规范企业实体；`canonical_name` 去重键按审核规则生成 |
| `job_sources` | `company_id UUID FK?`, `name text`, `source_type varchar(32)`, `base_url text`, `access_policy jsonb`, `license_status varchar(24)`, `enabled boolean`, `poll_interval_seconds int`, `last_success_at timestamptz?` | 登记许可/采集间隔；`license_status=approved/pending/disabled`；来源必须获授权才启用 |
| `source_sync_runs` | `source_id UUID FK`, `status varchar(24)`, `started_at`, `finished_at?`, `fetched_count int`, `changed_count int`, `error_code text?`, `error_summary text?` | 采集运行记录；状态 `running/succeeded/failed/partial` |
| `jobs` | `company_id UUID FK?`, `source_id UUID FK?`, `source_job_id text?`, `owner_user_id UUID FK?`, `visibility varchar(12)`, `title text`, `description_summary text?`, `source_url text?`, `location_text text?`, `job_category varchar(64)?`, `employment_type varchar(32)?`, `graduation_year int?`, `degree_requirement varchar(32)?`, `min_experience_months int?`, `salary_min numeric?`, `salary_max numeric?`, `salary_currency char(3)?`, `salary_period varchar(12)?`, `posted_at timestamptz?`, `first_seen_at timestamptz`, `last_verified_at timestamptz?`, `verification_status varchar(24)`, `current_snapshot_id UUID?`, `is_listed boolean` | `public` 或 `private`；私有岗位强制 `owner_user_id`，公开来源岗位要求 `source_id`；状态见下文 |
| `job_snapshots` | `job_id UUID FK`, `version int`, `content_hash char(64)`, `source_url text?`, `object_key text`, `original_mime_type text`, `fetched_at timestamptz`, `source_published_at timestamptz?`, `extracted_fields jsonb`, `fetch_metadata jsonb`, `parser_version text?` | 不可变快照；`UNIQUE(job_id,version)`；相同 `content_hash` 不产生新版本 |
| `job_evidence` | `job_id UUID FK`, `snapshot_id UUID FK`, `field_name varchar(100)`, `source_excerpt text`, `char_start int?`, `char_end int?`, `source_url text?`, `extraction_method varchar(32)`, `confidence numeric(5,4)?`, `review_status varchar(24)` | Evidence 与对应 Snapshot、Job 同属同一职位（服务端验证）；审核可纠错但原快照不改 |
| `job_change_events` | `job_id UUID FK`, `old_snapshot_id UUID?`, `new_snapshot_id UUID?`, `change_type varchar(32)`, `change_fingerprint char(64)`, `diff_summary jsonb`, `detected_at timestamptz` | `UNIQUE(job_id, change_type, change_fingerprint)`；变化事件与通知去重关联 |
| `job_imports` | `user_id UUID FK`, `job_id UUID FK`, `source_url text?`, `input_type varchar(16)`, `import_hash char(64)`, `parse_status varchar(24)`, `imported_at timestamptz` | 用户导入默认私有；`UNIQUE(user_id,import_hash)`；`input_type=link/text/pdf` |
| `job_embeddings` | `job_id UUID FK`, `snapshot_id UUID FK`, `embedding_model text`, `dimension int`, `embedding vector`, `chunk_index int`, `text_hash char(64)` | `(snapshot_id,embedding_model,chunk_index) UNIQUE`；维度与模型绑定，索引按模型/维度构建 |
| `saved_job_searches` | `user_id UUID FK`, `name varchar(100)`, `filters jsonb` | `(user_id,name) UNIQUE`；只读写本人记录；同名保存更新条件 |

### 2.1 岗位状态与字段语义

- `open_confirmed`：根据可靠来源已确认开放，必须有核验时间。
- `closed_confirmed`：来源明确关闭或经过已定义的可靠重复核验判定。
- `unverified`：用户导入或尚无可靠核验。
- `stale`：最近可靠核验时间超过 14 天。管理员批量标注或链接检查成功后更新核验时间，操作记录写入现有审计表。
- `suspected_removed`：职位从来源消失但缺少正式关闭依据。

`posted_at` 是来源披露的发布时间，`first_seen_at` 是本站首次发现，`last_verified_at` 是最近可靠核验时间。`source_sync_runs.failed` 不应触发职位 `closed_confirmed`。

`last_checked_at` 用于轮转复核，状态未知时保留最近可靠核验时间。`jobs.current_snapshot_id` 与岗位 ID 使用复合外键。原始字节写入私有对象桶，浏览器通过受可见性保护的快照接口读取标准化 JD。岗位 JSON 字段保留判定依据和分类结果，中文检索使用 `pg_trgm` 与规范化搜索文本。

`0003_cn_market` 增加 `job_sources.market` 和 `jobs.country_code`，两个值均为 `CN` 才能通过国内公开岗位的可见性过滤。私人导入继续按账户所有权访问。迁移停用旧 Jobicy 来源，保留已有岗位、快照与同步记录。

### 2.2 去重与版本约束

- 同源身份：`UNIQUE(source_id,source_job_id) WHERE source_id IS NOT NULL AND source_job_id IS NOT NULL AND visibility='public'`。
- 私有导入：`UNIQUE(user_id,import_hash)`，导入条目始终独立归属用户；若提供相同来源链接，可在 UI 显示“疑似同一职位”，但不越权读取别人的私有原文。
- 跨源实体解析：通过候选职位匹配和人工审核做去重合并；原 `source_id/source_job_id/source_url` 及快照必须可追溯。
- 快照生成：对标准化原始内容计算 `content_hash`；内容未变化仅更新核验时间，不创建重复 `job_snapshots`。
- `jobs.current_snapshot_id` 必须引用同一个 `job_id` 下的快照；服务端在事务中设置，必要时增加复合外键。

### 2.3 关键 SQL 约束示例

```sql
CREATE TABLE jobs (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  company_id uuid NULL REFERENCES companies(id),
  source_id uuid NULL REFERENCES job_sources(id),
  source_job_id text NULL,
  owner_user_id uuid NULL REFERENCES users(id),
  visibility varchar(12) NOT NULL CHECK (visibility IN ('public', 'private')),
  title text NOT NULL,
  source_url text NULL,
  verification_status varchar(24) NOT NULL DEFAULT 'unverified'
    CHECK (verification_status IN (
      'open_confirmed','closed_confirmed','unverified','stale','suspected_removed')),
  posted_at timestamptz NULL,
  first_seen_at timestamptz NOT NULL DEFAULT now(),
  last_verified_at timestamptz NULL,
  current_snapshot_id uuid NULL, -- 快照创建后追加同职位约束/引用
  is_listed boolean NOT NULL DEFAULT true,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT ck_job_visibility_owner CHECK (
    (visibility='public' AND owner_user_id IS NULL AND source_id IS NOT NULL)
    OR (visibility='private' AND owner_user_id IS NOT NULL)
  ),
  CONSTRAINT ck_job_verified_time CHECK (
    verification_status <> 'open_confirmed' OR last_verified_at IS NOT NULL
  )
);
CREATE UNIQUE INDEX uq_jobs_public_source_identity
  ON jobs(source_id, source_job_id)
  WHERE visibility='public' AND source_id IS NOT NULL AND source_job_id IS NOT NULL;
CREATE INDEX ix_jobs_public_search ON jobs(job_category, graduation_year, last_verified_at DESC)
  WHERE visibility='public' AND is_listed=true;
CREATE INDEX ix_jobs_private_owner ON jobs(owner_user_id, created_at DESC)
  WHERE visibility='private';
```

上述 SQL 展示**核心不变量**，非完整 `jobs` 建表脚本；完整迁移须将本节字段表中的职位字段全部纳入。同理，Source、Snapshot 和 `current_snapshot_id` 的 FK 按迁移顺序建立。

## 3. 检索、匹配与技能关联域（FR-05、FR-07、FR-10）

| 表 | 关键字段（除通用列） | 约束/说明 |
|---|---|---|
| `skills` | `canonical_name text`, `slug varchar(128)`, `category varchar(64)`, `parent_skill_id UUID FK?`, `description text?`, `knowledge_level varchar(32)?`, `is_active boolean` | `slug UNIQUE`；父技能只能形成层级，不应出现环 |
| `skill_aliases` | `skill_id UUID FK`, `alias text`, `normalized_alias text`, `locale varchar(12)` | `UNIQUE(normalized_alias,locale)`；歧义词需审核后归一 |
| `skill_prerequisites` | `skill_id UUID FK`, `prerequisite_skill_id UUID FK`, `source_type varchar(24)`, `review_status varchar(24)` | `PRIMARY KEY(skill_id,prerequisite_skill_id)`；禁止自环和全图环 |
| `job_skill_requirements` | `job_id UUID FK`, `snapshot_id UUID FK`, `skill_id UUID FK`, `requirement_type varchar(32)`, `origin varchar(24)`, `evidence_id UUID FK?`, `extraction_version text?`, `confidence numeric(5,4)?` | `required/preferred/prerequisite`；`jd_explicit/platform_inferred`；显式要求必须有 Evidence |
| `job_match_results` | `user_id UUID FK`, `job_id UUID FK`, `profile_version int`, `snapshot_id UUID FK`, `eligibility varchar(12)`, `match_score numeric(5,2)?`, `reasons jsonb`, `skill_gaps jsonb`, `model_version text?`, `calculated_at timestamptz` | `eligible/ineligible/unknown`；仅当前用户可读取；缓存结果按版本失效 |

`job_skill_requirements` 中 `origin=jd_explicit` 只可用于有证据的明确要求；推荐学习的先修知识须用 `origin=platform_inferred, requirement_type=prerequisite`。`skills` 是可复用概念；技能掌握证据归 `profile_skills` 和学习进度，不写入公共技能字典。

**中文检索**：职位全文可建立规范化 token、`pg_trgm` 或已验证的中文分词索引；向量检索使用 `job_embeddings`。职位资格硬过滤和可见性过滤必须在语义结果返回前执行。

**pgvector 索引示意**（具体维度取决于选择的模型）：

```sql
-- 假设当前 embedding 模型输出 1536 维；模型变更需同步调整索引和入库校验
CREATE INDEX ix_job_embeddings_hnsw_1536
  ON job_embeddings
  USING hnsw ((embedding::vector(1536)) vector_cosine_ops)
  WHERE dimension = 1536 AND embedding_model = 'configured-model-id';
CREATE INDEX ix_jobs_title_trgm ON jobs USING gin (title gin_trgm_ops);
```

这要求 `embedding_model` 精确匹配实际模型配置，不能使用示例字符串部署生产索引。版本迁移时可并行保留新旧模型向量，待重新索引完成后切换查询。

## 4. Agent 研究与证据报告域（FR-08～FR-09）

2026-12-05 兼容扩展：`ResearchRequest.allow_model_synthesis` 默认 `false`，仅与本次 `allow_external_model=true` 同时满足时向模型发送岗位证据综合分析；不继承旧任务的扩大授权。`report_body.decision` 可空，包含 `version=decision-v2`、报告侧重点、`profile_used`、逐岗位建议、技能优先级、行动清单、`synthesis_mode=local/model/fallback` 和可空的带证据 `narrative`。`ResearchMatch.skills` 默认为空，证据摘录接受 1～2000 字符，旧版 500 字符前缀仍合法。所有新增部分在发布与读取时校验来源、岗位/快照配对、证据关联；档案版本变化隐藏整份旧决策与摘要。继续使用现有 JSONB 和模型用量表，无 DDL 或 Alembic 变更。旧报告 `decision=null` 使用旧展示方式，不自动调用模型补写。

阶段 05 交付运行与恢复字段、两步运行检查及报告表结构。阶段 06 在 `research_runs.research_input` 保存类型化问题和授权范围，在 `research_tasks.result_summary` 保存步骤产物，并持久化报告、结论及证据关系。`research_runs.parent_run_id` 关联原研究，`tool_calls` 跨恢复代次累计。报告读取时重新校验岗位与证据访问权限，档案版本变化后隐藏旧匹配内容。

| 表 | 关键字段（除通用列） | 约束/说明 |
|---|---|---|
| `research_runs` | `user_id UUID FK`, `question text`, `requested_output varchar(32)`, `input_job_ids jsonb`, `include_profile boolean`, `profile_version int?`, `status varchar(24)`, `graph_version text`, `prompt_version text`, `idempotency_key text?`, `locked_by text?`, `lease_expires_at timestamptz?`, `last_heartbeat_at timestamptz?`, `cancel_requested_at timestamptz?`, `report_id UUID?`, `parent_run_id UUID?`, `started_at timestamptz?`, `finished_at timestamptz?`, `error_code text?`, `estimated_cost numeric(18,8)` | 状态枚举见 §4.1；同用户幂等键唯一；终态不可逆 |
| `research_tasks` | `run_id UUID FK`, `task_id varchar(64)`, `plan_version int`, `kind varchar(16)`, `objective text`, `depends_on jsonb`, `status varchar(24)`, `result_object_key text?`, `result_summary jsonb?`, `attempt_count int`, `started_at timestamptz?`, `finished_at timestamptz?`, `error_code text?` | `UNIQUE(run_id,task_id)`；重规划新增 task_id，不重用旧 ID |
| `run_events` | `run_id UUID FK`, `seq bigint`, `event_type varchar(64)`, `task_id varchar(64)?`, `payload jsonb`, `created_at timestamptz` | `UNIQUE(run_id,seq)`；按 `run_id,seq` 进行 SSE 回放 |
| `research_reports` | `run_id UUID FK`, `user_id UUID FK`, `title text`, `summary text`, `report_body jsonb`, `snapshot_ids jsonb`, `profile_version int?`, `model_id text?`, `prompt_version text`, `graph_version text`, `generated_at timestamptz`, `visibility varchar(12)` | `run_id UNIQUE`；P0 仅私人报告；报告必须关联 Run 归属 |
| `report_claims` | `report_id UUID FK`, `claim_key varchar(128)`, `claim_text text`, `claim_kind varchar(32)`, `uncertainty text?`, `validation_status varchar(24)` | `UNIQUE(report_id,claim_key)`；区分事实、推断、学习建议 |
| `claim_evidence` | `claim_id UUID FK`, `evidence_id UUID FK`, `relation_type varchar(24)` | 复合主键 `(claim_id,evidence_id)`；证据授权检查 |
| `model_usage` | `user_id UUID FK`, `run_id UUID FK?`, `provider text`, `model_id text`, `request_key text`, `prompt_tokens bigint`, `completion_tokens bigint`, `estimated_cost numeric(18,8)`, `currency char(3)`, `status varchar(24)`, `recorded_at timestamptz` | `request_key UNIQUE`；仅计费摘要；不存敏感 Prompt |
| `quota_reservations` | `user_id UUID FK`, `run_id UUID FK?`, `quota_type varchar(32)`, `reserved_amount numeric(18,8)`, `settled_amount numeric(18,8)`, `currency char(3)?`, `status varchar(24)`, `expires_at timestamptz` | `status=reserved/settled/released/expired`；配额事务化 |
| `enqueue_outbox` | `event_key varchar(128)`, `event_type varchar(64)`, `aggregate_id UUID`, `payload jsonb`, `status varchar(16)`, `attempt_count int`, `available_at timestamptz`, `delivered_at timestamptz?`, `last_error text?` | `event_key UNIQUE`；状态 `pending/processing/delivered/failed` |

阶段 05 运行补充字段为 `workflow`、创建请求的 `request_id`、`traceparent`、`generation`、`lease_token`、`deadline_at` 和 `next_event_seq`。Outbox 以 `(aggregate_id,generation)` 唯一，固定记录 `queue_name`，使用 `dispatch_token` 保护投递确认。额度表以 `(run_id,quota_type)` 唯一，保存 `quota_day`（UTC）。模型用量保留预计和实测的 Token 与 USD 成本，`pending` 或 `unknown` 按预留值计入预算。该表不保存模型请求正文或结果。

### 4.1 Research Run 状态

```text
queued → running → succeeded | failed | cancelled | budget_exceeded
running → awaiting_input → queued
running → recovery_pending → queued | failed
```

`queued` 允许用户取消；终态不可逆。恢复任务不产生新的 Run 身份。业务状态以 `research_runs` 为准，Graph Checkpoint 属独立运行时数据。

### 4.2 Research 幂等与租约索引

```sql
CREATE UNIQUE INDEX uq_research_run_idempotency
  ON research_runs(user_id, idempotency_key)
  WHERE idempotency_key IS NOT NULL;
CREATE INDEX ix_research_runs_user_created
  ON research_runs(user_id, created_at DESC);
CREATE INDEX ix_research_runs_recovery
  ON research_runs(status, lease_expires_at)
  WHERE status IN ('running', 'recovery_pending');
CREATE UNIQUE INDEX uq_research_task_id ON research_tasks(run_id, task_id);
CREATE UNIQUE INDEX uq_run_event_seq ON run_events(run_id, seq);
CREATE INDEX ix_run_events_replay ON run_events(run_id, seq);
CREATE UNIQUE INDEX uq_report_run ON research_reports(run_id);
```

**序号分配**：Run Event `seq` 由事务内的 per-run sequence（如更新 `research_runs.next_event_seq` 并返回新值）完成；并发 Worker 不允许通过 `MAX(seq)+1` 在无锁情况下生成序号。建议为 `research_runs` 增加 `next_event_seq bigint NOT NULL DEFAULT 0`。

**报表终态事务**：先事务写入 `research_reports` / `report_claims` / `claim_evidence`、将 `research_runs.status` 更新为 `succeeded` 并写终态 `run_events`；事务提交后 SSE Reader 才能看到终态与完整报告。单次失败只保存已验证、已允许访问的证据和错误码，不生成伪成功报告。

### 4.3 Queue、Checkpoint 与数据库关系

- **arq/Redis**：只承载排队消息、限流计数及可失效缓存，不是最终业务状态权威源。
- **Transactional Outbox**：创建 Run、配额预留和 `enqueue_outbox` 在一笔 DB 事务内完成；可靠派发器发送后标记已送达。
- **Checkpointer**：使用 `langgraph-checkpoint-postgres` 官方 `AsyncPostgresSaver`，Graph `thread_id = str(run_id)`；`careeragent_checkpoints` 内部表由 `python -m app.research_runtime init-checkpoints` 调用官方 `setup()` 维护。Worker 在同一连接持有该 Run 的 PostgreSQL advisory lock，业务写入另校验当前租约令牌。
- **恢复**：超时租约由 Scheduler 回收，按业务 Run、Checkpoint、Task Result 的实际状态决定恢复或安全失败。
- **Schema 清理**：用户删除 Run 时同步清理业务数据与指定 Thread 的 Checkpoint；存储回收应有失败重试记录。

## 5. 岗位学习中心域（FR-10～FR-14）

`0006_learning` 初始化技能词典、建议先修、已审核资料及题库。`learning_plan_jobs` 保存固定 `(job_id,snapshot_id)`。技能对 JD 的映射按当前词典从有权读取的快照证据计算，返回词典版本和精确的原文区间。计划任务保存生成时的先修索引及估算时间，学习状态、笔记、自评及练习反馈独立保存。导师会话按拥有者读取，用递增序号避免多标签页相互覆盖。

| 表 | 关键字段（除通用列） | 约束/说明 |
|---|---|---|
| `learning_resources` | `title text`, `url text`, `resource_type varchar(32)`, `language varchar(12)`, `difficulty varchar(24)`, `provider text?`, `license_status varchar(24)`, `review_status varchar(24)`, `last_checked_at timestamptz?`, `summary text?` | 只向 AI Tutor 推荐审核通过的真实资源；URL 去重 |
| `skill_resources` | `skill_id UUID FK`, `resource_id UUID FK`, `relevance_rank int` | `PRIMARY KEY(skill_id,resource_id)` |
| `learning_plans` | `user_id UUID FK`, `title text`, `status varchar(16)`, `target_type varchar(24)`, `weekly_minutes int?`, `target_date date?`, `generation_params jsonb`, `version int`, `based_on_profile_version int?`, `is_generated boolean`, `confirmed_at timestamptz?` | `draft/active/archived`；生成先为 draft，确认后 active |
| `learning_plan_jobs` | `plan_id UUID FK`, `job_id UUID FK`, `snapshot_id UUID FK?` | `PRIMARY KEY(plan_id,job_id)`；计划与目标职位版本关联 |
| `learning_plan_items` | `plan_id UUID FK`, `skill_id UUID FK`, `title text`, `objectives jsonb`, `resource_ids jsonb`, `estimated_minutes int?`, `position int`, `status varchar(20)`, `completed_at timestamptz?`, `user_notes text?`, `version int` | 状态 `not_started/in_progress/completed`；排序在同一计划内唯一 |
| `user_skill_progress` | `user_id UUID FK`, `skill_id UUID FK`, `self_assessment varchar(24)?`, `learning_status varchar(20)`, `allow_matching boolean`, `last_studied_at timestamptz?`, `practice_summary jsonb` | `UNIQUE(user_id,skill_id)`；学习完成与职业技能证据分离 |
| `learning_sessions` | `user_id UUID FK`, `skill_id UUID FK?`, `plan_id UUID FK?`, `title text?`, `status varchar(16)`, `model_id text?`, `last_message_at timestamptz?` | 会话私人可见；与 Research Run 独立 |
| `learning_messages` | `session_id UUID FK`, `seq bigint`, `role varchar(16)`, `content text`, `citation_resource_ids jsonb`, `model_usage_id UUID FK?`, `created_at timestamptz` | `UNIQUE(session_id,seq)`；`user/assistant/system_summary`；内容授权范围受限 |
| `practice_questions` | `skill_id UUID FK`, `question_type varchar(16)`, `prompt text`, `options jsonb?`, `answer_key jsonb`, `explanation text?`, `review_status varchar(20)`, `version int` | `single_choice/multiple_choice/short_answer`；仅审核题目公开 |
| `practice_attempts` | `user_id UUID FK`, `question_id UUID FK`, `answer jsonb`, `score numeric(5,2)?`, `feedback text?`, `grading_method varchar(24)`, `submitted_at timestamptz` | `rule/llm_assisted/manual`；仅本人可见 |

### 5.1 技能先修图约束

- `skills.parent_skill_id` 描述分类层级；`skill_prerequisites` 描述**学习先修依赖**，二者语义不同。
- 禁止 `(skill_id=prerequisite_skill_id)`；应用服务每次新增边时在事务中检测是否形成有向环，并保证并发修改同一图的串行安全（可使用数据库 advisory lock 或版本约束）。
- 计划排序以拓扑排序为基本条件，允许在满足依赖的前提下用户手动调整。
- 课程/知识资源必须关联真实 URI 与审核状态，不能从 LLM 输出直接写入 `learning_resources` 已审核记录。

### 5.2 学习计划状态与版本

`learning_plans.version` 用于编辑和激活的乐观锁，前端发送 `expected_version`，更新操作使用 `WHERE id=:id AND user_id=:uid AND version=:expected_version`。重新生成创建新计划版本或草稿，不能覆盖 `user_skill_progress` 和历史 `practice_attempts`。

## 6. 求职管理、订阅与站内通知域（FR-15～FR-16）

| 表 | 关键字段（除通用列） | 约束/说明 |
|---|---|---|
| `saved_jobs` | `user_id UUID FK`, `job_id UUID FK`, `created_at timestamptz` | `PRIMARY KEY(user_id,job_id)`；重复收藏幂等 |
| `applications` | `user_id UUID FK`, `job_id UUID FK?`, `manual_company_name varchar(200)?`, `manual_job_title varchar(200)?`, `stage varchar(20)`, `applied_on date?`, `next_action_at timestamptz?`, `notes text`, `is_archived boolean`, `version int` | 站内、手动站外两类记录互斥，投递日期由用户填写，版本号保护并发编辑 |
| `application_events` | `application_id UUID FK`, `seq int`, `from_stage varchar(20)?`, `to_stage varchar(20)`, `changed_at timestamptz`, `note text?` | `PRIMARY KEY(application_id,seq)`，按单次投递的阶段序号排序 |
| `subscriptions` | `user_id UUID FK`, `name varchar(100)?`, `filter_json jsonb`, `target_job_id UUID FK?`, `frequency varchar(12)`, `enabled boolean`, `active_since timestamptz` | `UNIQUE(user_id,target_job_id)` 限制单岗位订阅。筛选订阅校验企业、城市、类别和技能条件，恢复订阅时更新 `active_since` |
| `notifications` | `user_id UUID FK`, `subscription_id UUID FK?`, `job_change_event_id UUID FK`, `available_at timestamptz`, `read_at timestamptz?` | `UNIQUE(user_id,job_change_event_id)`。详情来自岗位变更及其快照，读取时重新校验公开来源 |

投递阶段规范：`preparing/submitted/assessment/interview/offer/rejected/withdrawn/closed`；阶段回退或更正记录到 `application_events`，不删除历史。对关联岗位的记录以 `(user_id, job_id)` 建立部分唯一索引（`job_id IS NOT NULL`）。手动站外记录按自身 UUID 区分，仅对记录所有者开放；未来确需对同一库内岗位记录多次申请再增加 `attempt_no` 扩展。

`0009_application_stage_notes` 为 `applications` 增加非空 `stage_notes JSONB`，已有记录默认为 `{}`。键为规范投递阶段，值含 `knowledge_points`、`interview_questions`、`coding_questions`、`reflection`，各字段最长 10000 字符。补丁按阶段和字段合并，显式空字符串用于清空字段，未提交字段保留。变更沿用 `expected_version` 并发控制和所有者校验，归档、转阶段保留备注。原 `notes` 字段继续保存整体投递备注。

通知由已提交、具有可核验来源且命中生效订阅的 `job_change_events` 生成，消费状态记在 `job_change_events.notification_processed_at`。同一用户命中多条规则时，记录最早可见的时间。收件箱通过变更事件读取来源快照，退订后仍保留此前已生成的通知。

## 7. 管理、反馈、分析与审计域（FR-17～FR-19）

| 表 | 关键字段（除通用列） | 约束/说明 |
|---|---|---|
| `user_feedback` | `user_id UUID FK`, `target_type varchar(24)`, `target_id UUID?`, `category varchar(32)`, `message text`, `status varchar(20)`, `handled_by UUID FK?`, `handled_at timestamptz?`, `resolution_note text?` | 状态为 `open/in_review/resolved/rejected`，所有者删除时级联清除反馈原文 |
| `admin_audit_logs` | `actor_user_id UUID`, `action varchar(64)`, `target_type varchar(24)`, `target_id UUID`, `reason text`, `before_summary jsonb`, `after_summary jsonb`, `request_id varchar(36)` | 数据库触发器禁止修改、删除与清空。操作人保留 UUID，审计摘要采用字段白名单 |
| `product_events` | `day date`, `event_name varchar(64)`, `event_version int`, `count int` | 按 UTC 日与事件名称、版本聚合。无用户、会话或对象标识，保留 90 天 |
| `account_deletion_requests` | `user_id UUID FK?`, `token_hash varchar(64)`, `status varchar(16)`, `attempts int`, `error_code varchar(40)?`, `next_attempt_at timestamptz`, `completed_at timestamptz?`, `expires_at timestamptz` | 清理状态为 `pending/retrying/completed`。完成后解除用户关联，回执从受理日起有效 30 天 |

服务从同步任务、研究队列和待重试清理生成运行告警。岗位证据审核保留原快照，下架标记 `jobs.moderation_hidden` 独立于来源同步状态。删除处理先停用账户并撤销会话，随后清理对象、队列、Checkpoint 和 PostgreSQL 私有记录，向量行随私有快照级联删除。迁移回退要求先完成已受理的删除请求。

## 8. 最小索引、外键与完整性规则

### 8.1 高频索引

| 查询路径 | 关键索引 |
|---|---|
| 公开职位搜索 | `jobs(visibility,is_listed,job_category,graduation_year)` + 文本/向量索引 |
| 最新职位与变化 | `jobs(last_verified_at DESC)`、`job_change_events(job_id,detected_at DESC)` |
| 来源同步 | `source_sync_runs(source_id,started_at DESC)` |
| 职位版本与来源 | `job_snapshots(job_id,version DESC)`、`job_evidence(snapshot_id,field_name)` |
| 用户投递/收藏 | `saved_jobs(user_id,created_at DESC)`、`applications(user_id,updated_at DESC)` |
| 研究任务 | `research_runs(user_id,created_at DESC)`、`research_tasks(run_id,status)`、`run_events(run_id,seq)` |
| 学习中心 | `learning_plan_items(plan_id,position)`、`user_skill_progress(user_id,skill_id)` |
| 站内通知 | `notifications(user_id,read_at,created_at DESC)` |
| Outbox 派发 | `enqueue_outbox(status,available_at)`，只对待处理状态建立部分索引 |

### 8.2 通用 CHECK 与外键行为

- `CHECK`：所有计数和金额 `>= 0`；比例或评分范围符合业务定义；`salary_max >= salary_min`（均非空时）；`graduation_year` 合理范围通过业务校验。
- FK 删除策略：用户私有历史可经受控级联清理；公共职位、快照、证据 `ON DELETE RESTRICT` 或归档；审计日志遵循保留策略。
- `updated_at`：通过应用 UoW 统一维护或数据库触发器维护，不混用不可预测的多套更新时间规则。
- **数据隔离**：所有私有资源查询必须带用户身份授权；可在后续增加 PostgreSQL RLS 作为 Defense in Depth，但不能替代应用鉴权。
- **关联一致性**：跨表逻辑条件（快照所属职位、报告证据归属、Learning Plan 与目标职位可见性）由事务服务校验，必要时增加复合唯一约束/复合外键。

### 8.3 所有权和可见性策略

```text
VisibleJob(user, job) = job.visibility == public
                       OR (user authenticated AND job.owner_user_id == user.id)
OwnerPrivate(user, record) = record.user_id == user.id
CanSeeEvidence(user, evidence) = VisibleJob(user, evidence.job)
CanSeeReport(user, report) = report.user_id == user.id
CanEditLearning(user, plan) = plan.user_id == user.id
```

请求中的 `user_id` 参数不得作为可信授权来源。文件对象存储由后端签发短期授权访问，不能通过可猜对象键直接读取。

## 9. 存储生命周期和删除策略

| 类型 | 存储 | 生命周期原则 |
|---|---|---|
| 简历、私有 JD、导出文件 | S3 兼容私有桶 | 用户主动删除后进入可重试清理任务；禁止公共读 |
| 官方/授权 JD 快照 | S3 兼容对象存储 | 不可变版本；依据来源许可和产品保留策略清理 |
| Embedding | PostgreSQL pgvector | 随原快照授权及模型版本更新；用户删除时清理对应私有向量 |
| 研究 Run 和报告 | PostgreSQL | 用户可访问/删除；关联任务事件与 Checkpoint 清理 |
| 学习会话、进度、练习 | PostgreSQL | 用户可导出/删除，任务结果不泄露给其他用户 |
| Session/验证码 | PostgreSQL | 过期即不可用；Scheduler 定期清理 |
| Redis 缓存/队列 | Redis | TTL 和队列一致性策略；业务事实不单独保存在 Redis |
| 运维日志/Trace | 日志后端 | 脱敏，按数据保留与合规策略过期删除 |

用户删除流程：标记请求 → 停止新任务及撤销会话 → 清理私有数据库记录和派生向量 → 删除对象文件 → 清理相关 LangGraph Thread → 记录结果；失败进入有界重试和人工运维队列。备份到期清理策略需在正式隐私政策中明确。

## 10. Schema Migration 实施顺序

| 迁移批次 | 涉及实体 | 交付检查 |
|---|---|---|
| `0001_core_auth` | citext、users、sessions、tokens、profiles、consents、auth_rate_limits | 登录/权限迁移与索引 |
| `0002_job_sources` | companies、job_sources、source_sync_runs、jobs、job_snapshots、job_imports | 来源与私有职位身份规则 |
| `0003_evidence_retrieval` | job_evidence、job_change_events、job_embeddings、saved_job_searches、pg_trgm | 快照证据、岗位版本差异与混合检索。阶段 03 技能标签保存于岗位与快照，独立技能图见后续阶段。 |
| `0004_resume_matching` | resumes、profile_skills、job_match_results | 个人数据隔离与版本控制 |
| `0005_research` | research_runs、tasks、events、reports、claims、claim_evidence、usage、quota、outbox | 事务 Outbox、幂等与恢复 |
| `0005_runtime_tracing` | research_runs.traceparent | 保留创建请求到投递和恢复的追踪上下文 |
| `0005_research_workflow` | research_runs 的输入、重跑与预算，research_tasks 的阶段与产物 | 真实研究、来源与报告；证据删除时清理关系 |
| `0006_learning` | resources、plans、items、sessions、messages、practice、progress | 先修图、计划乐观锁 |
| `0007_actions_notifications` | saved_jobs、applications、application_events、subscriptions、notifications | 收藏/投递/通知去重 |
| `0008_admin_ops` | user_feedback、admin_audit_logs、product_events、system_alerts、user_deletion_requests | 运营与删除流程 |

**实施注意**：`jobs.current_snapshot_id`、`research_runs.report_id` 等双向依赖可先建可空列，再在相应目标表建成后新增外键；不要依靠自动建表绕过 Alembic。`saved_jobs` 等关联表使用复合主键时不再额外分配 `id`。

## 11. 数据访问层与事务契约

- Repository 对外提供带访问范围的类型化查询，例如 `list_visible_jobs(principal, filters)`、`get_report_for_owner(user_id,run_id)`；不暴露任意 SQL 给 Agent。
- Service 操作通过 UoW 提交；外部副作用经 Outbox。SSE 事件生成与 Run 更新在同一事务内完成，读者只读取已提交数据。
- Connector 原始数据写入对象存储后再在数据库内提交引用；对象未提交引用的上传由清理任务回收。
- 对高并发可变实体采用唯一键、条件更新或乐观锁：计划版本、Run 租约、额度预留、通知去重。
- `GET /api/v1/jobs` 查询必须在候选筛选与结果查询两个阶段执行 `VisibleJob`，避免向量索引导致权限泄露。

## 12. 数据层验收清单

- [ ] Alembic 全部迁移在新 PostgreSQL 上可运行，重复启动不会覆盖 Schema。
- [ ] `users`、`jobs`、`job_snapshots`、`job_evidence` 与 `run_events` 的唯一约束及 FK 实际生效。
- [ ] 源数据重复同步不重复生成公开职位/不变快照；私有导入不被其他用户搜索。
- [ ] 研究 Run 创建、Outbox 派发、任务取消/恢复、报告终态遵守事务边界。
- [ ] SSE 断线使用 `(run_id,seq)` 有序回放；并发写事件不重复 ID。
- [ ] 技能先修图拒绝环；学习计划修改冲突返回明确 `409`。
- [ ] 收藏、投递记录与订阅消息不重复产生不可预期的记录。
- [ ] 用户删除能够覆盖关系数据、向量、对象存储与 Checkpoint；审计保留有明确策略。
- [ ] 执行字段类型和索引说明与 `AGENT_DESIGN.md`、`ARCHITECTURE.md` 一致。

## 13. 实现参考

- [PostgreSQL](https://www.postgresql.org/docs/)
- [pgvector](https://github.com/pgvector/pgvector)
- [SQLAlchemy 2.x](https://docs.sqlalchemy.org/en/20/)
- [Alembic](https://alembic.sqlalchemy.org/)
- [LangGraph Checkpoints](https://docs.langchain.com/oss/python/langgraph/persistence)

## 校招招聘类别（2026-12-03）

2026-12-04查询契约补充：JobPage增加company_facets数组（CompanyFacet.name为公司名、count为大于等于1的实际可见校招岗位数），旧客户端可忽略附加字段。仅聚合已有jobs数据；不增加列、表或迁移，不读取全局companies主表给所有用户展示。默认空数组兼容旧响应，前端空响应不回退到固定公司列表。

复用 `jobs.employment_type varchar(32)`，新增业务值 `daily_internship`、`conversion_internship`，`campus` 表示应届生正式岗。新查询字段 `recruitment_category` 为以上三值枚举，旧 `employment_type/scope` 字段继续兼容；没有新增列、表或迁移。JobSummary的employment_type返回对应值。

受控官方采集附带 `RecruitmentContext(category,evidence,mapping_version=campus-v1)`，在 `job_snapshots.fetch_metadata.recruitment_context` 和 `job_evidence` 中分别保存项目元数据与字段证据。普通导入Schema不接受官方上下文。旧目录按ID、来源、标题和当前快照清单审查后设置is_listed=false并记AdminAudit，不删除外键、快照、收藏、投递或用户记录；查询核验状态也不能绕过is_listed。推荐薪资参考集排除退出目录的记录。

2026-12-04删除补充：用户明确要求删除后，未知类别未上架目录项通过受控维护服务物理清理。有历史引用的jobs/job_snapshots保留必要存根，is_listed=false、shared_with_members=false；job_evidence只保留引用摘录。存根extracted_fields仅含删除说明及空职责/要求，fetch_metadata含content_deleted、reason、deleted_at、previous_content_hash；hash对应删除说明，parser_version=deleted-v1，对象原文同样替换为说明。无引用快照、证据、向量、导入去重记录实际删除，报告、匹配、投递及备注不级联删除。统一request_id关联清理审计；操作清单为服务器root私有运维文件，无新表或迁移。
