# PDF 智能填写与服务器发布实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** 完整个人档案、PDF 智能提取、多选求职意向、DeepSeek 服务器接通与可重复发布手册。

**Architecture:** 复用 profiles、resumes、Research Worker、Outbox 和 ModelGateway；新增 resume_parse 类型及兼容加列迁移。先生成可编辑预览，人工确认后才写档案。

**Tech Stack:** Vue 3 / TypeScript / FastAPI / Pydantic / SQLAlchemy / PostgreSQL / arq。

**Spec:** [PROFILE_RESUME_DESIGN.md](../../PROFILE_RESUME_DESIGN.md)，用户已确认两部分划分及预览确认流程。

## Global Constraints

- FR-02/FR-07/FR-18，AT-06/AT-07/AT-15/AT-18；保持所有权、版本冲突和删除语义。
- 城市、方向、类型均为复选框多选，旧类型迁移为列表。
- 联系字段本地提取；持久授权与本次授权同时成立才发送脱敏履历。
- 密钥只白名单写入服务器私有配置，源码及文档不含凭据；不提交、不手动 push。

## Review Focus

未授权、授权撤回、跨账号读取、模型编造、任务执行中确认、删除派生字段、失败时保留预览、旧类型兼容及服务器回滚。

## Task 1: 后端档案与后台解析

文件：api/account_contracts.py、api/resume_contracts.py、db/accounts.py、db/resumes.py、迁移 0012_profile_resume、services/profiles.py、services/resumes.py、services/resume_ai.py、domain/resume_profile.py、services/research.py、workers/runtime.py、integrations/llm_gateway.py。

- [x] 编写字段/本地解析/请求适配/原文约束测试，观察 4 项失败。
- [x] 实现字段、迁移、兼容 DTO、来源追踪和删除语义。
- [x] 使用既有预算及运行队列，持久 run_id，重查授权并约束输出来源。
- [x] 隔离数据库覆盖授权、越权、版本冲突、确认前不覆盖和删除，验证迁移降级再升级。

## Task 2: 个人中心与契约

文件：ProfilePage.vue、ResumeManager.vue、ResumeContentFields.vue、api/resumes.ts、api/schema.d.ts、tests/e2e/resumes.spec.ts。

- [x] 构建共享简历字段表单及三组复选框。
- [x] 接通上传、本次 AI 授权、状态轮询、取消和确认。
- [x] 重建 OpenAPI；验证联系方式可校对、多选刷新持久化。
- [x] 完成最终 lint/typecheck/契约/测试/子路径构建及审查。

## Task 3: 服务器发布及文档

文件：infra/server/deploy_release.py、docs/SERVER_RUNBOOK.md、SERVER_DEPLOYMENT.md、PRD/ARCHITECTURE/DATA_SCHEMA/AGENT_DESIGN/PLAN/ACCEPTANCE。

- [x] 核对线上部署、DeepSeek 官方接口并验证合成简历真实调用。
- [x] 编写白名单配置、锁、成对备份、兼容迁移、原子切换与失败回滚脚本。
- [x] 同步文档并打包不含私密数据的发布归档。
- [x] 完成备份、部署、HTTPS 真实 PDF/AI/确认/删除验收；同步源码副本和维护记录。
- [x] 记录实测结果、限制及符合 Conventional Commits 的建议提交信息。

## 执行记录

直接在现有工作区执行：主实现是用户已有未追踪文件，Git worktree 无法保留这些文件。未执行 Git 提交。已观察完整独立数据库测试 158 passed / 4 skipped；后续变更按相关性复验。审查通过 requesting-code-review 技能委派只读 reviewer。
