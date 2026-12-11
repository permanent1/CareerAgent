# 自主 Agent、MCP 与 ItemCF Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** 交付自主团队研究、MCP 在线工具与真实参与排序的 ItemCF 混合岗位推荐。
**Architecture:** 保留 LangGraph/Worker/领域服务边界；模型原生工具循环和团队调度使用现有持久任务日志。MCP 独立 Web Server 与客户端隔离网络访问，推荐使用请求内有界共现计算及分页前排序。
**Tech Stack:** Python 3.12+、FastAPI、SQLAlchemy、LangGraph、官方 MCP SDK、Vue 3、TypeScript。
**Spec:** `docs/superpowers/specs/2026-12-11-autonomous-agents-mcp-recommendation-design.md`

追加授权：实现后，用户要求本地运行及提交到 GitHub。已执行本地恢复、迁移与启动；Git 提交和推送到 `feat/autonomous-mcp-itemcf`，不包含合并主分支或服务器部署。最终验证见 `docs/ACCEPTANCE.md` 的 2026-12-11 记录。

## Global Constraints

- 遵循已批准设计中的授权、权限、预算、来源、过滤与冷启动规则。
- 默认 4 次团队调度、每 Agent 3 步；Search 最多 5 项、Fetch 最多 12,000 字符。
- ItemCF 最近 180 天、每用户 100 项、至少 3 人共现、Top-K 20；内容/协同/质量权重 0.6/0.3/0.1。
- 不提交、推送或部署；在当前工作目录创建功能分支，保留用户已有文件。
- 每项实现先新增有意义的失败测试，再实现并验证；外部依赖通过最低边界替换或真实本地协议服务器测试。

## Review Focus

- 旧授权请求不得扩大外发范围；Matching 个人结果不能发送模型或 MCP。
- 恢复时不能重发已记录但无持久响应的模型调用。
- MCP 响应结构、错误/超时与恶意网页内容不能改变权限。
- 推荐不可使用未授权用户/私有岗位，不可在分页后排序。
- 旧报告、日期排序与已有 API 默认行为保持兼容。

### Task 1: ItemCF、数据授权与推荐闭环

**Files:** 新增 `backend/app/domain/collaborative.py`、`backend/app/services/job_recommender.py`、推荐 Repository/评估 CLI、`0013` 迁移及测试；修改 profiles/accounts DTO、jobs/recommendations、ProfilePage、RecommendationPanel。
**Interfaces:** `scored_jobs(db, owner, candidates, at)` 提供 SQL 分页前排序与可展示评分；JobSummary 的 recommendation 保留旧字段并增加模式、算法与原因。不得修改 research/MCP 文件。
- [x] 写手算共现、阈值、冷启动、授权、私有岗位、稳定分页与展示一致性失败测试并运行。
- [x] 实现独立 ItemCF 算法、有界数据库聚合、同源推荐评分/排序及 Profile 授权与迁移。
- [x] 增加时间留出 Recall@K/NDCG@K 评估命令，数据不足明确输出不可评估。
- [x] 运行推荐/账户/岗位回归并自审；更新任务记录。

### Task 2: MCP Web 服务与客户端

**Files:** 新增 `backend/app/integrations/mcp_web.py`、`web_research.py`、`backend/app/mcp_web_server.py` 及协议/安全测试；修改 `job_links.py` 复用受控抓取、pyproject/uv.lock。
**Interfaces:** `async call_web_tool(settings, name, arguments) -> dict` 只接受 web_search/web_fetch，返回 `sources` 列表；source 含 `id,url,title,excerpt,fetched_at,content_hash`。Settings 字段由主实施者统一添加：`mcp_web_url`, `mcp_web_token`, `mcp_web_timeout_seconds`, `web_search_api_key`, `mcp_web_host`, `mcp_web_port`。Server 支持 Streamable HTTP，默认仅回环绑定。
- [x] 先写搜索响应、Fetch SSRF、敏感查询、MCP 真实握手/工具调用和错误/限制失败测试并运行。
- [x] 核对官方 SDK API 并锁定依赖；实现受控 Search/Fetch、MCP Server/Client 生命周期。
- [x] 运行原有链接安全及新增测试；交付启动/配置接口给 Task 3/4。

### Task 3: 模型工具循环与自主团队

**Files:** 修改 llm_gateway、research_graph、新增 research_team/prompt 模块及团队/网关测试。
**Interfaces:** 根实施者添加 ResearchRequest.allow_agent_reasoning/allow_web_access 与 ReportBody.agent_collaboration/web_sources；团队结果协作对象使用 `mode,messages,rounds,limitations`，messages 为 `sender,recipient,summary,evidence_ids`；在线 source 契约同 Task 2。配置字段 research_team_max_rounds=4、research_agent_max_steps=3。
- [x] 写原生 tool_calls 解析/执行/返回、动态委派与交流、权限/预算/轮次、仅规划不外发及未知响应恢复失败测试。
- [x] 扩展 ModelGateway，复用计量/重试；团队状态与模型/工具结果复用 workflow_task；工具结果持久后再进入下一模型步骤。
- [x] 接入 LangGraph orchestrate 并保留本地分支；最终可信报告加协作与在线来源，团队不替换领域资格判断。
- [x] 运行研究相关回归与新测试；自审。

### Task 4: 统一契约、页面、运行配置与验收

**Files:** core/config、research_contracts/routes、ResearchPage、ResearchReportView、前端生成契约、环境/Compose/deployment 与五份规范文档。
**Interfaces:** 承接 Tasks 1–3，统一新增 DTO，旧 JSON 默认字段兼容。
- [x] 新授权字段与配置校验先写失败测试；实现中央字段后通知各模块。
- [x] 页面独立自主/在线授权、协作摘要、在线来源、模式与限制；生成 OpenAPI 类型。
- [x] 更新部署命令与规范，测试迁移、全部后端、前端 lint/typecheck/test/build/API 一致性及可运行 E2E。
- [x] 独立代码审阅，处理重要问题；记录精确验证项和未运行原因；生成中文 Conventional Commit 建议，不执行提交。
