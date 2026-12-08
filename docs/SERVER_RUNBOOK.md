# CareerAgent 服务器部署操作手册

更新：2026-12-02。本文件记录可重复执行的部署流程；历史发布和资源说明见 [SERVER_DEPLOYMENT.md](SERVER_DEPLOYMENT.md)。不保存 SSH 密码、管理员密码或 API Key。

## 服务器与运行位置

| 项目 | 配置 |
| --- | --- |
| 正式网站 | https://pengfeifei.top/careeragent/ |
| SSH | `ubuntu@111.230.145.67`，使用持有者的私有凭据 |
| 源码 | `/opt/careeragent/releases/<release>`；`/opt/careeragent/current` 指向当前版本 |
| Python | `/opt/careeragent/venv/bin/python`，Python 3.12 |
| 私有配置 | `/etc/careeragent/app.env`，root:careeragent，0640 |
| API | `careeragent-api`，127.0.0.1:18694 |
| 后台服务 | `careeragent-worker`、`careeragent-ingestion`、`careeragent-scheduler` |
| PostgreSQL | `careeragent-server-postgres-1`，127.0.0.1:15433，PostgreSQL 17 + pgvector |
| Redis / S3 | 127.0.0.1:16381 / 127.0.0.1:18335，仅本机 |
| 数据 / 备份 | `/var/lib/careeragent` / `/var/backups/careeragent` |
| Nginx | `/etc/nginx/snippets/careeragent.conf`；已有证书和主站配置 |

服务器还运行其他项目。仅操作本项目服务、release 和配置，不覆盖主站、共享证书、其他项目模型密钥或数据库。网站前缀为 `/careeragent/`，后端仍提供 `/api/v1` 契约。

## 本地验证与打包

在 backend 执行 `uv run --locked ruff check app tests`、`uv run --locked pytest -q`。集成测试使用独立、已迁移的 PostgreSQL 测试库，通过 `CAREERAGENT_TEST_DATABASE_URL` 注入，不能指向生产库。

在 frontend 执行：

```powershell
npm run api:check
npm run lint
npm run typecheck
npm test
npm run test:e2e -- tests/e2e/resumes.spec.ts --workers=1
$env:CAREERAGENT_WEB_BASE='/careeragent/'
npm run build
```

打包源码为 source.tar.gz，包含 backend、frontend 源码和锁文件、docs、infra 及根目录部署配置；排除 `.env`（保留 `.env.example`）、`.git`、`.collection`、node_modules、.venv、缓存、日志、数据库转储和私人文件。打包 `frontend/dist/` 为独立 web.tar.gz，保持解压后路径 `frontend/dist/index.html`。将两个归档及 `infra/server/deploy_release.py` 通过已验证主机密钥的 SFTP/SSH 上传到 /tmp，不将凭据放入命令参数。

## DeepSeek 配置

本次模型为 `deepseek-flash`，端点 `https://api.deepseek.com`。接口适配依据 [DeepSeek Chat Completions 文档](https://api-docs.deepseek.com/api/create-chat-completion/)：使用 JSON Object 输出、`max_tokens`、关闭 thinking，响应再做本地 Schema 校验。不要仅以“已填 API Key”判断接通，须执行一次合成简历的结构化输出验证。

只将以下白名单配置从本地 `.env` 注入服务器；不复制本地的 DATABASE_URL、PUBLIC_BASE_URL、管理员或存储配置：

```dotenv
LLM_API_BASE_URL=https://api.deepseek.com
LLM_API_KEY=<从私有配置注入，不填写在本文或 Git>
LLM_MODEL_ID=deepseek-flash
LLM_INPUT_USD_PER_MILLION=<预算单价，单位美元>
LLM_OUTPUT_USD_PER_MILLION=<预算单价，单位美元>
LLM_TIMEOUT_SECONDS=12
RESUME_MODEL_TIMEOUT_SECONDS=30
LLM_MAX_ATTEMPTS=2
```

本轮保留持有者 `.env` 中的输入 2、输出 8 作为保守预算单价，**不代表供应商真实账单价格**。价格随模型与时段变化，调整预算应核对 [官方计价](https://api-docs.deepseek.com/quick_start/pricing/)。已有每用户 Token、单次研究和全局每日成本限制继续生效。模型端点可用不等于向量服务启用；本站向量搜索仍需独立配置。SMTP 也单独配置。

私有模型配置以 JSON 对象临时上传，例如 `/tmp/careeragent-model-config.json`，仅包含白名单键。通过 SSH stdin 传输或上传后设置权限 0600，禁止输出内容。发布脚本成功或进入切换阶段失败都会删除该临时文件；准备阶段失败时须人工删除临时文件。

## 服务器发布

先阅读现有 `/opt/project-backups/metadata/project-hub/docs/OPERATIONS.md`，核对当前版本及四个服务状态。然后运行：

```bash
sudo /opt/careeragent/venv/bin/python /tmp/careeragent-deploy-release.py \
  --source /tmp/careeragent-source.tar.gz \
  --web /tmp/careeragent-web.tar.gz \
  --model-config /tmp/careeragent-model-config.json
```

脚本执行成对数据库/对象备份，再取得平台同步锁与本项目备份锁；解压新 release、校验路径、保留旧静态资源、备份运行配置及旧 release 指针、校验新配置。随后仅停止原先活动的四个服务，运行 Alembic、原子切换配置与 current，恢复原活动服务并验证 readiness、release_check、Nginx。出错切回原 release 与原配置；兼容 Schema 保留，不自动破坏性降级。本轮增加 `0012_profile_resume`，不改变依赖锁文件或外部服务端口。

```bash
sudo systemctl is-active careeragent-api careeragent-worker careeragent-ingestion careeragent-scheduler
sudo /opt/careeragent/venv/bin/python /opt/careeragent/env-run.py -m app.release_check
sudo journalctl -u careeragent-api -u careeragent-worker -n 40 --no-pager
sudo nginx -t
```

部署不修改 Nginx 路由，因此只校验配置，无需 reload。数据库、上传 PDF、现有 UUID 和登录账号保留。静态构建和模型配置必须同版本发布，避免页面入口已显示而服务端接口不存在。

## 上线验收

从实际 HTTPS 地址登录，打开个人中心，检查简历字段、五城市复选框及方向/类型多选，保存并刷新。上传合成 PDF，先验证预览不覆盖档案；保存第三方处理授权并勾选本次 DeepSeek 授权，确认任务 202、Worker 执行和终态成功，再校对确认、刷新核对、下载及删除。用另一个测试账号验证无权访问原件和解析运行。检查研究页面的模型规划授权入口，运行小额度真实模型请求。未配置 SMTP 不宣称邮件链路已验收。

验证结束后同步不含私密数据的源码与说明到 `/opt/project-backups/metadata/project-hub/apps/careeragent/`，更新平台维护记录，由既有定时同步机制处理；不手动执行未经授权的 Git push。源码归档必须扫描私有运行配置中的密钥原文，防止意外进入源码副本。

## 备份与回滚

`careeragent-backup.timer` 每天服务器时间 04:20 成对备份到 `/var/backups/careeragent/daily`，保留最近 30 份。手动触发 `sudo systemctl start careeragent-backup.service`，完成后检查服务结果及最新 manifest。只恢复本项目先前活动的服务。

发布前配置及旧指针位于 `/var/backups/careeragent/before-profile-resume-<UTC>/`。代码回滚先保护当前数据，再暂停本项目服务、切换 current 到记录中的旧 release、恢复匹配配置并重启原活动服务。`0012_profile_resume` 为加列兼容迁移，旧代码可保留该 Schema；直接 downgrade 会丢弃新字段。需要恢复数据时使用同一备份中的数据库、对象和私有配置，并重放备份后的删除请求。禁止 `docker compose down -v` 或回滚其他项目登记。

## 本次发布结果

2026-12-05 研究报告 v2：更新 API、Research Worker 与前端静态产物即可，沿用迁移 `0012_profile_resume`，无新增依赖。`RESEARCH_SYNTHESIS_TIMEOUT_SECONDS` 可选，默认45秒；每次模型请求同时调整 HTTP 与总体超时，并受 Run 截止时间及原配额限制。部署命令沿用本文现有发布脚本，不传 `--model-config`，保留服务器私有模型密钥与价格配置。新请求授权岗位证据综合分析，旧请求的规划授权不扩大。旧报告保持原格式；重新研究才产生 v2。具体版本、回滚指针、备份与验收以 [ACCEPTANCE.md](ACCEPTANCE.md) 为准。

公司目录补采版本支持campus-v1/v2两种映射，其他版本拒绝。`GET /api/v1/jobs`增加只读company_facets字段，按当前会话、is_listed及三类招聘类别聚合；公司选项和官网目录无静态名单回退。新增采集配置在`frontend/scripts/additional-campus.mjs`，与原`collect-campus-jobs.mjs`共同使用：设置CAREERAGENT_COMPANIES为对应公司，CAREERAGENT_JOBS_PER_CATEGORY为1～500。采集与正式导入仍先核对公开来源、类别证据、地点和正文，使用原管理员CLI及既有同步/数据锁。当前版本、数量和备份见ACCEPTANCE.md；本轮不新增迁移、配置或运行依赖。

2026-12-04未知类别清理：先发布匹配源码，然后使用env-run.py执行该release下的`infra/server/purge_unconfirmed_jobs.py --plan /tmp/careeragent-campus-plan.json --manifest /var/lib/careeragent/unconfirmed-cleanup-20261204.json`。脚本要求root，先备份、持锁和暂停原活动服务；完成或失败均恢复原服务。清单含审核摘要、操作ID、提交结果、对象进度，权限0600；失败重跑相同命令，不能删除清单后直接重做。必要用户引用保留删除存根，原文不再存在；备份仍按30份保留，恢复旧备份须重放本清理。新采集批次只通过带RecruitmentContext的官方CLI导入。运行配置、迁移和依赖无变化。

发布后的版本、备份与真实烟测结果记入 [ACCEPTANCE.md](ACCEPTANCE.md)，以实际执行结果为准。
