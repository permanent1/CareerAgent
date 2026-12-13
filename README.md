# CareerAgent

面向计算机求职者的岗位情报、AI 求职研究和学习工作台。当前已实现邮箱账户、国内岗位广场、简历确认、可解释匹配、带快照引用的求职研究、岗位学习、投递、订阅和运营后台。详见 [分阶段开发计划](docs/PLAN.md)。

新增自主研究与推荐增强：Supervisor 调度独立专业 Agent，使用原生工具调用与有来源的消息交流；通过 MCP 接入 Web Search/Fetch；推荐采用 ItemCF 与内容/质量混合算法并处理冷启动。自主推理、在线访问和协同数据贡献均有独立授权。模型和在线服务需配置后才能使用，参见[运行配置](docs/DEPLOYMENT.md#2026-12-11-自主-agent--mcp--itemcf-增强)与[设计](docs/superpowers/specs/2026-12-11-autonomous-agents-mcp-recommendation-design.md)。

## 使用 Docker Compose 启动

需要 Docker Engine 和 Docker Compose v2 或以上版本。第一次启动会拉取基础镜像并安装锁定的依赖。

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
docker compose --profile mail-test up -d --build --wait
docker compose exec -T api python -m app.release_check
```

macOS 或 Linux 可使用 `test -e .env || cp .env.example .env`。默认地址如下。

| 服务 | 地址 |
|---|---|
| CareerAgent | http://127.0.0.1:5173 |
| API 文档（开发环境） | http://127.0.0.1:8000/docs |
| API 健康检查 | http://127.0.0.1:8000/health/live · http://127.0.0.1:8000/health/ready |
| Mailpit 本地测试收件箱 | http://127.0.0.1:18025 |

Compose 提供 PostgreSQL 16 与 pgvector、Redis 7.4、S3 兼容的 SeaweedFS 私有桶、API、Web、研究 Worker 和 Scheduler。一次性 `migrate` 服务先升级业务库并初始化 LangGraph Checkpoint，再启动 API 与异步进程。依赖及应用的宿主端口仅绑定到回环地址。环境模板中的示例配置用于本地开发。数据库、Redis 与对象存储使用具名卷，`docker compose down` 保留本地数据。

`/health/live` 检查 API 进程。`/health/ready` 分别检查数据库连接、Redis 和 S3 桶，任一依赖未配置或不可用时返回 `503`。`/api/v1/status` 用于页面检测与 API 的连接。API 返回的 `X-Request-ID` 可在结构化请求日志中查询。

发布前检查命令同时核对 Alembic 版本和 Checkpoint 表，并输出已登记国内来源和近期核验可投递岗位数量。检查结果中邮件和模型的「已配置」表示设置存在，真实服务验收见 [部署与恢复手册](docs/DEPLOYMENT.md) 和 [阶段验收报告](docs/ACCEPTANCE.md)。

打开站点的「登录 → 注册账户」，先验证管理员提供的注册口令，再设置用户名与密码。用户名为 3–32 位中文、英文字母、数字或下划线，密码为 6–128 字符。注册不需要邮箱和 SMTP。服务端用 `REGISTRATION_PASSPHRASE_HASH` 配置口令的 Argon2id 摘要，未配置时关闭新注册；不要将口令原文写入源码或前端。登录成员可以查看管理员共享的官方采集岗位，个人导入、档案、收藏与投递仍隔离。旧邮箱账号继续可以登录，旧邮箱找回密码仍依赖 SMTP，Mailpit 仅作本地测试。`PUBLIC_BASE_URL` 要对应打开前端时使用的协议、主机和端口。

管理员可在「运营后台 → 用户管理」搜索与分页查看用户，修改用户名、角色、账户状态和密码。修改需填写原因并核对数据版本，变更会撤销目标用户的旧会话；不显示或返回原密码。不能在用户管理中停用自己、移除自己的管理权限或停用最后一名管理员。云端管理员的账号口令保存在本机 `.collection/cloud-login.txt`，实际凭据不进入源码备份。

使用 `.env.example` 在本机启动时，登录页默认填入 `admin`，输入密码 `123456` 即可登录管理员账户。已有 `.env` 可添加 `DEV_ADMIN_PASSWORD=123456`。启用条件为 `APP_ENV=development`、`PUBLIC_BASE_URL` 使用回环地址或 RFC1918 局域网 IPv4 地址，且配置了该密码。邮箱登录仍可使用。联调和生产配置会拒绝该账户及其开发会话。

## 在宿主机开发

需要 Node.js 22.x（至少 22.12）或 24.x，以及 uv 和 Python 3.12。要使用账户功能，先创建 `.env` 并运行 `docker compose --profile mail-test up -d postgres redis object-storage mailpit`，也可配置已有的宿主机服务。改变 PostgreSQL 密码时，连接 URL 中的密码需要进行 URL 编码。Compose 使用内部服务名，复杂密码可用 `COMPOSE_DATABASE_URL` 覆盖其默认连接串。

后端终端

```powershell
cd backend
uv sync --locked
uv run --locked alembic upgrade head
uv run --locked python -m app.research_runtime init-checkpoints
uv run --locked python -m app
```

前端终端

```powershell
cd frontend
npm ci
npm run dev
```

前端 Vite 将 `/api` 代理到 `127.0.0.1:8000`，可通过 `CAREERAGENT_API_TARGET` 指定其他本地 API 地址。更改 Pydantic 或路由契约后，从 `frontend/` 执行 `npm run api:generate` 更新类型。

## 同一 Wi-Fi 访问

Windows 可在项目根目录一键启动

```powershell
powershell -ExecutionPolicy Bypass -File .\start.ps1
```

脚本自动识别局域网 IP、检查依赖及端口，启动 API、前端、Worker 和 Scheduler，并输出统一访问地址。保持终端打开，按 Ctrl+C 停止本次启动的服务。日志保存在终端输出的临时目录。数据库、Redis 和对象存储需已按 `.env` 运行。首次使用先在 `frontend/` 执行 `npm ci`，后端通过 uv 安装锁定依赖。

存在多个网络接口时可指定 IP，例如 `.\start.ps1 -LanIP 192.168.1.97`。使用 `-WebPort 5175 -ApiPort 8005` 更换端口，或使用 `-CheckOnly` 仅检查启动条件。

用 `ipconfig` 查找电脑的局域网 IPv4 地址，例如 `192.168.1.97`。前端监听 `0.0.0.0:5173`，后端通过 Vite 的 `/api` 代理访问。

后端终端从 `backend/` 执行

```powershell
$env:API_HOST = '127.0.0.1'
$env:API_PORT = '8000'
$env:PUBLIC_BASE_URL = 'http://192.168.1.97:5173'
uv run --locked python -m app
```

前端终端从 `frontend/` 执行

```powershell
$env:CAREERAGENT_API_TARGET = 'http://127.0.0.1:8000'
npm run dev -- --host 0.0.0.0 --port 5173
```

所有设备，包括运行服务的电脑，都通过 `http://192.168.1.97:5173` 访问，以匹配来源校验。Windows 防火墙需允许 Node.js 在专用网络接收连接。IP 改变后同步修改 `PUBLIC_BASE_URL` 并重启后端。Worker 和 Scheduler 终端使用相同的 `PUBLIC_BASE_URL`。

## 国内岗位同步与导入 JD

### 私人岗位采集

开发服务启动后，可从 `frontend/` 运行 `node scripts/sync-private-jobs.mjs`。脚本检查百度校招与实习、小红书校招与社招、DeepSeek 官方在招列表，按官网链接与企业岗位名去重，将新发现的中国大陆技术岗位加入管理员账号的「私人岗位」。默认连接 `http://127.0.0.1:5179`，可通过 `CAREERAGENT_PRIVATE_URL` 指定本机地址，密码沿用本机开发配置 `DEV_ADMIN_PASSWORD`。

加上 `--watch` 后立即采集一次，随后每小时刷新来源列表。进程运行期间会持续追加新发现的岗位，并保留之前收录的内容供个人参考。具体开放状态和投递截止日期以官网职位页为准。

### 授权招聘源

岗位广场只公开展示工作地点在中国大陆的岗位。页面提供腾讯、字节跳动、百度、阿里巴巴、华为、米哈游、小红书等招聘官网，以及覆盖更多企业的国内公共招聘入口。已有的 Jobicy 记录由迁移停用展示并保留历史数据。

取得允许公开展示和存储 JD 的国内企业或合作方数据后，先完成 `alembic upgrade head`，并配置可写的私有 S3 桶。选择当前运行方式执行对应命令。

```powershell
# Docker Compose，在仓库根目录
docker compose cp ./approved-china-jobs.json api:/tmp/approved-china-jobs.json
docker compose exec api python -m app.ingest_jobs --feed /tmp/approved-china-jobs.json
```

```powershell
# 宿主机，进入 backend/ 后执行
uv run --locked python -m app.ingest_jobs --feed /path/to/approved-china-jobs.json
```

数据文件使用 UTF-8 JSON。以下是空批次格式，`approval_reference` 填写实际授权的查验编号或协议引用。

```json
{
  "version": 1,
  "source": {
    "slug": "partner-example",
    "name": "授权来源名称",
    "homepage": "https://careers.example.com/",
    "listing_hosts": ["careers.example.com"],
    "approval_reference": "实际授权记录编号",
    "embedding_allowed": false
  },
  "jobs": []
}
```

每个 `jobs` 元素提供稳定的 `id`、`title`、`company_name`、`country_code`、`location_text`、职位级 `source_url`、允许展示的 `description`、实际核验时间 `verified_at` 和 `status`（`open`、`closed` 或 `suspected_removed`）。时间使用带时区的 ISO 8601 格式。`country_code` 应依据原职位的明确工作地点填写，单条仅归一个国家或地区。可选字段有 `job_category`、`employment_type`、`posted_at`、`deadline_at` 和经过核实的官方投递地址 `recruitment_url`，两个 URL 都须属于已登记的 HTTPS 主机。仅 `CN` 行写入岗位库。相同来源、相同 ID 更新原岗位。明确关闭填 `closed`，已知岗位经核查后疑似失效填 `suspected_removed`，批次缺席保留已有记录。单批最多 1,000 条、16 MiB。首次手动导入登记来源和许可配置，后续导入需要匹配。仅当授权同时允许将 JD 发送到配置的嵌入服务时启用 `embedding_allowed`。

登录后可在岗位广场导入自己的职位链接，或粘贴 JD 并补充标题、公司和地点。链接导入读取公开 HTTPS 页面中的结构化 `JobPosting` 或纯文本，无法读取时可直接粘贴。导入后的记录和搜索条件保存在本人账户。

默认启用关键词检索。要接通语义检索，配置 `JOB_EMBEDDING_URL`、`JOB_EMBEDDING_MODEL`、`JOB_EMBEDDING_DIMENSION` 和服务需要的 `JOB_EMBEDDING_API_KEY`。在 `backend/` 执行 `uv run --locked python -m app.embed_jobs --source-id <来源 UUID>`，Compose 环境可执行 `docker compose exec api python -m app.embed_jobs --source-id <来源 UUID>`。来源 ID 可从 `job_sources` 查到。设置 `JOB_EMBEDDING_SEARCH_ENABLED=true` 后，访客和选择「公开岗位」范围的用户可使用向量检索，查询会发给配置的模型服务。私有文本及包括私有岗位的登录搜索使用本地关键词查找。岗位更新后可重复执行索引任务。

## 简历与岗位匹配

在「个人中心」的「简历与技能证据」上传带文字层的 PDF（最多 4 MiB、25 页），或粘贴简历文本。页面先生成本地预览，可校对教育、经历和技能字段，再确认写入档案。表单中留空的字段保留原档案值。简历原件可在此下载或删除，删除会撤回仍归属该简历的档案字段、技能佐证和已有匹配分析。扫描件和加密 PDF 可改用文本或手工填写。

在岗位详情点击「分析匹配」，可查看学历、届别和工作经验的判断、引用的 JD、档案证据和技能缺口。技能说明会标出对应的项目或工作经历原文。每次分析按档案版本、岗位快照和规则版本保存。推荐会结合个人技能、经历与求职偏好，个人中心可关闭自动排序，或单独停用技能资料。当前简历解析和岗位匹配都在本站运行。

## AI 求职研究

登录后打开「AI 求职研究」。针对单个 JD 的问题可使用「岗位快答」，也可从岗位详情直接打开。跨企业对比和技能分析使用「深度研究」。可以指定岗位，或填写企业、检索词与城市。研究只使用可访问的岗位快照，公开范围会排除私人岗位。每份报告记录实际纳入样本、核验状态和参考快照。

顶部七个执行节点默认收起，点开可看输入、产物和本次的持久事件。历史报告可刷新回看，结束后的任务可重新发起。引用可打开原始 JD 快照。研究中断或额度不足时保留已取得且当前仍可访问的岗位材料。

勾选「本次使用我的档案」才执行个人匹配。档案版本变化后，历史报告隐藏旧版匹配信息。默认在本地规划和生成报告。部署方配置模型后，用户可单次授权将研究问题发送给模型规划，档案、简历和私人 JD 仍在本地处理。模型超时或返回无效计划时使用本地计划，并在报告中记录原因。

研究 API 使用 `POST /api/v1/research/answer` 提交单岗位快答，`POST /api/v1/research/runs` 创建异步研究。报告与部分样本分别在 `/runs/{run_id}/report` 和 `/runs/{run_id}/sources`，入口均在 `/api/v1/research` 下。`POST /runs/{run_id}/retry` 为终态研究创建新的 Run，SSE 继续使用现有的事件游标。

## 岗位学习中心

从岗位详情打开技能图谱，或从研究报告进入学习计划。也可以在学习中心选择多个岗位或学习方向。图谱区分 JD 明确要求、加分项、普通提及和建议先修，引用保留岗位快照和正文定位。窄屏默认显示有序文本列表。管理员可在知识详情管理技能别名和先修依赖，并处理词典反馈。

按周投入和目标日期生成草稿，确认前可调整顺序或移除任务。重新生成单独保存新草稿，学习状态、自评、笔记和练习反馈沿用已保存的记录。只有用户为该知识点开启匹配权限后，自评或通过的客观练习才进入岗位匹配。开放题给出自查提示。

学习导师使用知识库的入门、原理、实操与面试资料，可保存多轮会话。资料链接来自学习词典中的已审核文档。可选启用 `LEARNING_TUTOR_EXTERNAL_ENABLED`，并同时配置模型网关。单轮授权后模型仅根据问题选择讲解侧重点。连接失败时回退到本地知识库。

学习接口统一使用 `/api/v1/learning`，包含图谱、知识详情、个人计划、练习和导师会话。写操作遵循现有会话和 CSRF 规则。

## 收藏、投递与通知

在岗位详情或研究报告收藏岗位。「我的投递」提供收藏清单、投递看板、表格与新增入口。站内记录关联岗位，站外记录可手动填写企业和职位。阶段更正会追加历史，投递日期由用户填写。官方投递链接打开招聘方网页。

可订阅单个岗位，或按企业、城市、方向和技能组合订阅。通知来自可核验岗位变更，可以查看原始快照、标为已读、暂停和退订。「有变化时」按后台检测结果送达，「每天」在下一次北京时间 09:00 起显示。相同事件命中多条规则时只生成一条通知。

Scheduler 会消费已提交的岗位变更。自动接收运营方按许可更新的国内招聘 JSON 前，需先通过手动导入登记来源。在宿主机为 Scheduler 与 Ingestion Worker 设置同一个 `JOB_FEED_FILE`，并从 `backend/` 启动 `uv run --locked python -m app.research_runtime ingestion-worker`。Compose 中设置 `JOB_FEED_HOST_DIRECTORY` 指向授权文件目录，`JOB_FEED_FILE` 使用 `/careeragent-feeds/<文件名>`。文件只读挂载，可通过原子替换发布新版本。定时核验复用已登记来源的最小间隔和事实核验时间。默认无自动采集文件，私有手工导入仍适用于收藏、学习与投递记录。

## 验证

### 运营后台与账户数据

管理员可从顶部「运营后台」检查来源状态及失败代码、审核公开岗位和字段证据、处理反馈、维护技能与学习资源，并查看审计日志。停用来源或下架岗位会从公开读取路径移除相关内容。岗位名称和地点更正生成新的快照，原始招聘资料和旧快照保留。若授权源之后再次发布该岗位，后台可重新审核来源的新版本。

「个人中心」提供反馈进度、账户 JSON 和删除入口。简历原件在简历管理中单独下载。删除需要当前密码与明确确认，提交后立即撤销所有会话及密码重置凭证。保留页面显示的清理凭证链接可继续查询，共有效 30 天。Scheduler 在私有文件、数据库及研究状态全部清理后标记完成，依赖暂时不可用会自动重试。宿主机运行 Scheduler 时使用与 API 相同的 Redis 和 S3 配置。

看板按 UTC 日汇总固定名称和版本的操作次数，保留 90 天。只记录计数，不记录用户或会话 ID、IP、搜索词和私有正文。官方投递指标记录点击。生产部署需为加密数据库及对象备份设置至多 30 天保留期，通过恢复演练验证清理流程。恢复旧备份时，隔离对外访问并先重放备份后已受理的删除请求。如果使用启用了版本历史的对象桶，须在该保留期内一并清理非当前版本。

### 研究运行检查

在开发环境设置 `RESEARCH_RUNTIME_CHECK_ENABLED=true` 后，登录并在「AI 求职研究」点击「启动运行检查」。检查展示排队、Worker 开始、步骤进度、取消和终态。刷新页面可从历史记录重放。该入口只执行后台运行诊断。

用宿主机运行时，还需要在两个独立终端从 `backend/` 启动 Scheduler 与研究 Worker。

```powershell
uv run --locked python -m app.research_runtime scheduler
# 在另一个终端运行
uv run --locked python -m app.research_runtime worker
```

操作接口在 `/api/v1/research/runs`。创建和取消需携带会话及 `X-CSRF-Token`。创建请求正文为 `{"kind":"runtime_check"}`，建议在重试时复用 `Idempotency-Key`。事件接口以 SSE 返回，支持 `Last-Event-ID` 或 `?after=<seq>`。每日任务额度按 UTC 日计算，开始执行前取消或超时退回额度，开始后每个 Run 结算一次。

模型网关用显式配置的 OpenAI 兼容服务接收结构化 JSON，必须一并配置模型 ID 和输入、输出价格。默认没有模型凭据，运行检查无需配置这些值。业务层以 `run_id`、`task_id` 和调用编号关联用量，网关保留计量摘要。模糊的传输超时保留预算占用，避免重发可能已计费的调用。

结构化日志使用 `request_id`、`run_id`、`task_id` 和 `trace_id` 关联执行。配置 `OTEL_EXPORTER_OTLP_TRACES_ENDPOINT` 可将追踪发送到可信的 OTLP HTTP 端点。追踪只包含标识、阶段状态和错误码。

### 自动化检查

数据库集成测试使用独立的 PostgreSQL 测试数据库，需提供 pgvector、pg_trgm 与 citext。在后端目录将 `DATABASE_URL` 指向该库，执行 `uv run --locked alembic upgrade head`，再将 `CAREERAGENT_TEST_DATABASE_URL` 设置为同一地址。通过 `CAREERAGENT_TEST_REDIS_URL` 指定专用 Redis 测试数据库（例如使用 Redis 的 14 号数据库），可验证 arq 投递、队列丢失和 Worker 恢复。测试会写入账户、档案和隔离的岗位样例，请使用可丢弃的数据库。

在 `backend/` 运行

```powershell
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked pytest
```

在 `frontend/` 运行

```powershell
npm run api:check
npm run lint
npm run typecheck
npm test
npm run build
npx playwright install --only-shell chromium
npm run test:e2e
```

Playwright 自行启动测试用 API 和 Web 服务。账户浏览器用例需要 `CAREERAGENT_TEST_DATABASE_URL`（完成迁移的独立测试库）、`CAREERAGENT_TEST_MAILPIT_URL`（默认本地服务为 `http://127.0.0.1:18025`）和 `CAREERAGENT_TEST_SMTP_PORT`（默认 `11025`）。完整验证由 GitHub Actions 提供这些依赖，并执行容器启动、pgvector、Alembic 和 Redis 中断后的就绪检查。

产品和工程规范见 [PRD](docs/PRD.md)、[架构](docs/ARCHITECTURE.md)、[数据规范](docs/DATA_SCHEMA.md)、[Agent 设计](docs/AGENT_DESIGN.md) 与 [前端原型](ui-reference/careeragent.html)。

### 云端运行与岗位采集

已按授权部署到 [CareerAgent](https://pengfeifei.top/careeragent/)，也可通过服务器项目总控台进入。旧 IP 入口会跳转到 HTTPS 域名，后端 `PUBLIC_BASE_URL` 与实际访问来源一致。云端采用独立管理员账号，登录资料保存在本机忽略目录 `.collection/cloud-admin.json` 和 `.collection/cloud-login.txt`，不进入源码备份。本机开发仍使用原有的开发管理员配置。

岗位采集、范围与未完成来源见 [采集记录](docs/JOB_COLLECTION.md)。云端服务、子路径构建、数据备份与回滚见 [服务器部署说明](docs/SERVER_DEPLOYMENT.md)。旧的本机后端进程需要在原终端重启，才能加载最新接口与解析器；本次没有强制终止用户原有进程。
