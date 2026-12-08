# 现有服务器部署与维护

更新：2026-12-04。范围：FR-02～18，以及原有 P0 功能的部署运行。

## 当前部署：公司动态目录（2026-12-04）

当前release`/opt/careeragent/releases/profile-resume-20261204T101232Z`，上一版`profile-resume-20261204T083544Z`。新增18家公司523条，目录1,837条、28家公司；8个空公司选项移除。JobPage.company_facets按可信会话统计实际可见校招，筛选和官网目录同步动态生成，无全局私有公司泄露。分类支持campus-v2及既有v1，数据库Schema、迁移、依赖和密钥配置不变。

真实成员37页枚举、28家公司逐项数量与三类筛选、匿名不泄露公司验证通过。最终4用户、3,031快照、5条投递及备注保留；备份`20261204T101838Z`（UTC）含数据库11,521,111字节、3,029对象，大小及SHA-256验证通过。四个服务与备份timer活动。明细与限制见[COMPANY_CATALOGUE.md](COMPANY_CATALOGUE.md)，验收见[ACCEPTANCE.md](ACCEPTANCE.md)。

## 上一轮部署与目录（2026-12-04）

当前release为`/opt/careeragent/releases/profile-resume-20261204T083544Z`，上一版`profile-resume-20261204T082844Z`。实际清理1,141条未知类别记录：物理删除1,108条，33条保留必要历史存根；原文对象1,245个删除或替换为说明，历史投递、备注、报告等指纹保持。随后新增阿里300、小米150、网易23条明确校园项目岗位，当前目录1,314条（应届796、日常345、转正173）。

清理后4用户、2,508快照、5投递及阶段备注保留。最终成对备份`20261204T084433Z`（UTC），数据库9,727,683字节、2,506个对象SHA-256和大小复核通过，原活动服务及备份timer已恢复。清理清单位于root私有`/var/lib/careeragent/unconfirmed-cleanup-20261204.json`，备份仍按30份保留；恢复旧备份须重放删除操作。无迁移、运行依赖、环境变量或模型配置变化。复跑与续做见[SERVER_RUNBOOK.md](SERVER_RUNBOOK.md)，验收见[ACCEPTANCE.md](ACCEPTANCE.md)。下文为历史部署记录。

访问地址：https://pengfeifei.top/careeragent/ 。旧 IP 入口自动跳转到此 HTTPS 域名。通过现有项目总控台登记，主首页由 helper 生成。未覆盖其他项目目录、数据库、模型配置、密钥或入口设置。

## 服务边界

| 组件 | 配置 |
| --- | --- |
| 稳定源码入口 | `/opt/careeragent/current`，指向独立 release |
| Python | `/opt/careeragent/venv`，Python 3.12，按锁定依赖安装 |
| API | `careeragent-api`，仅 `127.0.0.1:18694` |
| Research / Ingestion / Scheduler | `careeragent-worker`、`careeragent-ingestion`、`careeragent-scheduler` |
| PostgreSQL 17 + pgvector | 独立 `careeragent-server-postgres-1`，仅 `127.0.0.1:15433` |
| Redis | 独立 `careeragent-server-redis-1`，仅 `127.0.0.1:16381` |
| 私有对象存储 | 独立 SeaweedFS，S3 仅 `127.0.0.1:18335` |
| 数据目录 | `/var/lib/careeragent`，不在 Web 根目录 |
| 运行配置 | `/etc/careeragent/app.env`，root 与专用服务用户读取 |
| Nginx | `/etc/nginx/snippets/careeragent.conf`，仅主 HTTPS server 引入 |

使用既有 HTTPS 证书和 Nginx，不增加公网数据库、Redis 或对象存储端口。应用以非 root 专用用户运行，配置内存上限；研究 Worker 并发为 1，未加载本地大模型。数据库、缓存与对象容器的配置见 `infra/server/compose.yml`，服务模板也在该目录。

对象存储容器上限为 512 MiB，`GOMEMLIMIT=256MiB`。首轮批量备份在较小的容器限额下出现内存回收压力与读超时，调整后实际备份与哈希复核通过；不能只提高客户端超时掩盖资源问题。

## 路径和账号

前端构建设置 `CAREERAGENT_WEB_BASE=/careeragent/`；后端设置 `WEB_BASE_PATH=/careeragent/`，`PUBLIC_BASE_URL` 仍是 HTTPS origin。Vue Router、API、SSE 和简历下载共用项目前缀；邮件中的验证与重置链接也带前缀。公开接口契约仍为 `/api/v1`，由 Nginx 去除部署前缀后转发。

当前正式 origin 为 `https://pengfeifei.top`，必须与 `PUBLIC_BASE_URL` 以及 `infra/server/nginx.conf` 的规范地址一致。Nginx 只对 `/careeragent` 路径将 IP 或其他主机跳转到规范地址，保留路径和查询参数；不更改原始 `Origin` 请求头，不放宽后端来源校验。修改域名时应同时更新运行配置、该项目的反代模板、有效证书和登录烟测，不能仅增加 Nginx `server_name`。

生产登录烟测：在 `frontend/` 运行 `node scripts/check-deployed-login.mjs`。通过进程环境提供 `CAREERAGENT_CHECK_URL`（完整 HTTPS 项目地址）、`CAREERAGENT_CHECK_EMAIL`、`CAREERAGENT_CHECK_PASSWORD`，以及可选的逗号分隔 `CAREERAGENT_CHECK_ALIASES`。凭据从私有配置注入，不写入源码或命令历史。脚本通过真实浏览器表单验证登录、刷新、Secure/HttpOnly Cookie、外站来源拒绝和旧入口跳转，最后退出本次测试会话；不修改岗位与投递记录。

从本机迁移数据库与对象存储，并校验对象内容哈希，保留用户 UUID、岗位 ID、收藏、档案与投递备注。只为迁移过来的开发管理员配置新的云端登录邮箱和独立口令；不修改其他服务器项目的管理员。云端关闭开发管理员快捷登录，使用正常 HTTPS 会话及 Secure/HttpOnly Cookie。初始资料仅存放在本机忽略目录及服务器 root 私有 `/etc/careeragent/initial-admin.json`，不进入源码备份。

新注册使用用户名和密码，先验证管理员提供的口令，不依赖 SMTP。`REGISTRATION_PASSPHRASE_HASH` 只保存在私有环境中，存放 Argon2id 摘要；前端、接口响应、源码和文档均不包含口令原文。未配置时关闭新注册。有效注册凭证仅使用一次、10 分钟过期，注册和凭证消费在同一事务中执行。旧邮箱账号与现有数据保留；用户名账号忘记密码联系管理员，注册口令不能用于重置已有账号密码。

SMTP 目前未配置，旧邮箱找回密码尚未完成发信联调。2026-12-02 已从持有者本地私有配置白名单注入 DeepSeek，并验证真实 PDF 后台智能解析与确认写入。现有服务器其他项目的模型密钥没有复制或改写。向量服务仍未启用。最新操作步骤、配置单位、服务器信息及回滚见 [SERVER_RUNBOOK.md](SERVER_RUNBOOK.md)。

## 更新发布

1. 读取现有平台维护说明，确认资源、端口、当前 release 与 registry。
2. 在新的 release 目录准备源码、依赖和带前缀的前端构建，不覆盖线上数据。
3. 修改源码、Nginx 和平台备份元数据时持 `/opt/project-backups/sync.lock`；备份相关配置。数据维护同时避开本项目备份锁。
4. 通过 `env-run.py -m app.release_check` 检查数据库、Redis、对象存储、迁移与 Checkpoint。兼容迁移后切换 `current`，仅重启 CareerAgent 服务。
5. Nginx 修改先 `nginx -t` 再 reload。通过现有 helper 管理项目入口，不能只修改首页 HTML。
6. 从实际 HTTPS 入口验证登录、城市与公司组合筛选、分页、详情、原文、收藏、投递和阶段备注。核对原项目登记未改变。

本轮没有新增数据库迁移或改变 API 字段；复用既有 `0009_application_stage_notes`。来源链接与解析规则修正使用新快照，不覆盖历史版本。

后续用户名注册发布（2026-12-02）使用 `username-registration-20261202T043855Z`：新增 `0010_username_registration`，增加 `users.username`、可空旧邮箱以及 `registration_grants`。运行配置增加 `REGISTRATION_PASSPHRASE_HASH`，不要将原文加入 EnvironmentFile。新接口 `POST /api/v1/auth/registration-access` 签发注册凭证，`POST /api/v1/auth/register` 接收用户名、密码、凭证并返回 201；`/me` 返回可空邮箱与用户名，登录请求兼容旧 `email` 字段。部署时停止本项目写入服务、执行迁移、切换 release 并恢复先前活动的服务，不重置原账号或数据。有用户名账号后，代码回滚保留此兼容 Schema，不能降级删除用户名列。

当前云端为宿主 Nginx → `127.0.0.1:18694`，使用 Uvicorn 默认的精确信任回环代理，保留 X-Forwarded-For，注册限频按真实客户端记录。仓库通用 Compose 模式另外配置专用 Web 代理网络及精确信任列表，详见 DEPLOYMENT.md；此次云端不会改用该模式或改动现有容器网络。

成员岗位与用户管理发布（2026-12-02）使用 `member-admin-20261202T072234Z`、迁移 `0011_member_jobs`。经精确来源清单及正文哈希核对后共享 1,098 个官方岗位；不开放个人导入和共享之前的私有历史。共享去重空间与普通导入分开。初始管理员设置了指定用户名及口令，原 UUID、邮箱和业务归属保留；实际凭据仅在 root 私有初始配置与本机忽略目录交付。密码统一至少 6 位。

「运营后台 → 用户管理」支持查询、分页、改用户名、密码、角色与状态。修改须提供 `expected_updated_at` 与原因，串行校验操作者和目标，防止自锁定、移除唯一可用登录身份及管理员失效；变更撤销目标会话并写脱敏审计。个人数据不在用户管理响应中展开。

```bash
sudo systemctl status careeragent-api careeragent-worker careeragent-ingestion careeragent-scheduler
sudo journalctl -u careeragent-api -n 50 --no-pager
sudo /opt/careeragent/venv/bin/python /opt/careeragent/env-run.py -m app.release_check
sudo nginx -t
```

## 备份和回滚

`careeragent-backup.timer` 每天服务器时间 04:20 执行。只暂停本项目当时正在运行的写入服务，备份 PostgreSQL、自有对象桶和私有运行配置，完成后恢复原先运行的服务；已暂停的项目不会被自动启动。保存最近 30 份完成的备份，位置 `/var/backups/careeragent/daily`，目录 root 私有。初次迁移与发布前配置备份另行保留。

```bash
sudo systemctl start careeragent-backup.service
sudo systemctl status careeragent-backup.timer
```

回滚时先保存当前数据，再切换到兼容的上一 release 并仅重启本项目。数据库与对象必须成对恢复；不得用管理平台的旧 registry 回退其他项目，也不得用 `docker compose down -v` 清理数据。

源代码及部署说明备份到既有私有 `pengfeifei6/project-hub` 仓库的 `apps/careeragent/`，复用平台同步器和仓库写入凭据。运行数据库、对象、真实环境文件、口令与构建产物不进入 GitHub。每次部署更新该源码副本与平台维护记录，再执行：

PostgreSQL 扩展初始化 DDL 位于 `infra/postgres/migrations/01-vector.sql`，宿主机 Compose 引用同一路径。该文件属于可重建结构定义，可纳入既有迁移 SQL 备份白名单；运行数据 SQL 仍不纳入。此目录不替代后端 Alembic 迁移。

```bash
sudo python3 /opt/project-backups/sync.py --project project-hub
```

同步器可能因锁占用直接返回，必须核对 `last-success.json`、GitHub main commit 和关键文件哈希，不能仅凭退出码确认成功。

## 本次发布实测

最初岗位发布版本为 `/opt/careeragent/releases/20261202-final`。管理员可见 1,098 个岗位；该轮 948 条覆盖 29 家公司。HTTPS 登录、城市和公司组合筛选、原文及投递阶段备注持久化均通过。该轮数据库保留 2 个用户与原投递记录，原平台 10 个项目登记逐项一致。

上一轮版本为 `/opt/careeragent/releases/profile-resume-20261202T101204Z`，上一版为 `member-admin-20261202T072234Z`。新增兼容迁移 `0012_profile_resume` 与 DeepSeek `deepseek-flash`，只更新本项目模型白名单配置。独立用户的真实 HTTPS 验收覆盖 PDF → 后台 AI → 可编辑预览 → 确认 → 刷新 → 删除，以及三组意向多选、跨账户原件/任务拒绝和手机布局。发布前已执行成对备份，新版本 release_check 全部就绪；详细记录见 ACCEPTANCE.md。

首份完成的每日备份为 `20261201T171241Z`（UTC），数据库转储 5,113,310 字节、对象 1,439 个，逐个复核大小与 SHA-256 通过；包含 root 私有运行配置。备份后应用服务恢复、定时器启用。测试详情及外部服务待办见 [ACCEPTANCE.md](ACCEPTANCE.md)。

此前 PDF 版式修复版本为 `/opt/careeragent/releases/profile-resume-20261202T150821Z`，上一版为 `profile-resume-20261202T101204Z`。没有新增迁移或依赖，模型凭据保留原配置；简历增强请求默认窗口改为单独的 30 秒、最多 4,200 输出 Token。修复日期脱敏误判、多学历/带日期经历漏提取、重复文件失败重试及统一模糊失败提示。用户提供的真实 PDF 在临时私有账号实测：上传 201、AI 成功、1 段实习及 3 段项目、学校/学历/专业/毕业年份与日期准确提取、确认 200、刷新保留；双账户越权均 404。测试副本和临时账号已删除，原业务记录保留。发布前完整成对备份 `20261202T150809Z`（UTC），逐个校验 1,439 个对象及数据库 5,200,587 字节通过，4 个应用服务及备份定时器均活动。


## 控制台页面更新（2026-12-03）

上一轮 release 为 `/opt/careeragent/releases/profile-resume-20261202T175919Z`，上一版为 `profile-resume-20261202T175329Z`。release 名使用 UTC；北京时间为2026-12-03。筛选常驻和自动应用、推荐每页5条、可解释四维推荐指数、统一圆角页面和右下角操作提示已上线。推荐字段为接口计算结果，无新增数据库迁移、依赖或环境变量；现有 DeepSeek 凭据保留。计算依据与缺失数据处理见 [UI_REFRESH.md](UI_REFRESH.md)。

发布使用 `infra/server/deploy_release.py`，先完成成对备份，再切换 release 并恢复本项目服务。最终备份 `20261202T175906Z`（UTC）含数据库5,282,110字节和1,440个对象，逐个大小与SHA-256核验通过。临时验收账号及所属数据已清理，原4个用户、1,098个岗位、1,443个快照、4条投递和阶段备注保留。真实HTTPS验证和本地测试结果见 [ACCEPTANCE.md](ACCEPTANCE.md)。回滚沿用现有 current 原子切换和服务恢复流程；无需降级数据库。

## 紧凑首页与大厂增量（2026-12-03）

上一轮 release 为 `/opt/careeragent/releases/profile-resume-20261203T021342Z`，上一版为 `profile-resume-20261202T175919Z`。移除首页宣传区域、研究入口并入筛选标题栏、紧凑卡片及全站13px排版、固定并停靠的详情阅读区均已上线，加载时保留禁用占位以避免页面抖动。没有新增数据库迁移、运行依赖或环境变量，模型配置保留。

官方大厂增量通过受控CLI、同步锁和本项目备份锁导入，1,039条实际观察记录经来源去重后净增961个岗位。该轮成员可见2,059个岗位，其中字节300、华为303、美团301、京东139。非技术职位及无法确认国内地点的记录继续排除，没有新增小厂。采集规则、官方链接和复跑方法见 [JOB_COLLECTION.md](JOB_COLLECTION.md)。

发布前成对备份 `20261203T021321Z`（UTC）包含数据库8,340,493字节和2,405个对象，逐个核验大小与SHA-256通过。原4个用户、4条投递和阶段备注保留，快照2,407份；临时验收数据已清理。完整前端测试、正式HTTPS滚动稳定性与手机检查结果见 [ACCEPTANCE.md](ACCEPTANCE.md)。代码回滚沿用current指针切换，不删除本轮真实岗位或降级Schema。
## 校招专属目录（2026-12-03）

当前 release 为 `/opt/careeragent/releases/profile-resume-20261203T094905Z`，上一版为 `profile-resume-20261203T021342Z`。招聘类别筛选为应届生正式岗、日常实习、转正实习；新API参数为recruitment_category，保留旧scope/employment_type兼容。复用既有就业类型列，无新增迁移、运行依赖或环境变量；模型密钥未改动。

按全部2,059条旧记录的ID/快照清单进行目录替换，受控导入840条有官方项目证据的校招与实习记录，保留1条明确GRADUATE历史校招。当前目录841条（正式岗473、日常实习195、转正实习173），790条确认社招及1,141条类别未确认记录退出列表并留下审计；收藏、投递、备注、原快照及用户数据保留。

分类规则、采集入口和复跑方法见 [CAMPUS_CATALOGUE.md](CAMPUS_CATALOGUE.md)。旧社招JSON不允许再经官方CLI导入；旧Node采集入口自动转向校招专用采集器。回滚代码保留本轮分类及退出目录标记，不重新展示已退出的社招；不得降级删除历史记录。
最终清理后核对：4个用户、841个目录岗位、3,247份快照、5条投递及其阶段备注；四个应用服务和每日备份定时器活动。发布前成对备份已完成，清理后再次生成完整备份 `20261203T095543Z`（UTC），数据库11,840,375字节、3,245个对象逐个大小与SHA-256复核通过。PostgreSQL/Redis/S3/Schema/Checkpoint和Nginx检查通过。后台记录未删除，未重置用户密码、模型密钥或修改其他项目；源码文档通过私有配置扫描后同步至既有备份目录，未执行Git提交或手动push。
