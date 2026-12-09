# 部署、回滚与恢复

当前已按用户授权部署到现有服务器的 `/careeragent/` 子路径，运行配置及维护记录见 [服务器部署说明](SERVER_DEPLOYMENT.md)。以下保留通用部署、备份与恢复步骤。

## 部署前

1. 准备独立的数据库、Redis、专用私有 S3 桶和独立环境文件。用密钥服务或部署环境写入凭据。开发模板中有本机管理员与 Mailpit 配置，只有本机开发使用这些值。
2. 联调环境设置 `APP_ENV=staging`。配置 HTTPS 域名为 `PUBLIC_BASE_URL`，将 HTTPS 入口反向代理到 Web 回环端口，保留原始 Host、转发 HTTPS 协议，并关闭研究 SSE 路由的代理缓冲。保持数据库、Redis、对象存储和 API 的宿主端口绑定回环。删除联调环境的 `DEV_ADMIN_PASSWORD`，关闭 `RESEARCH_RUNTIME_CHECK_ENABLED`，通过运维流程为已验证的账户授予管理员角色。
3. 使用 `REGISTRATION_PASSPHRASE_HASH` 注入注册口令的 Argon2id 摘要，验证口令后完成用户名与密码注册；未配置时关闭新注册。在 Compose 的 `.env` 中用单引号包围摘要以保留 `$` 字符。旧邮箱找回密码另需设置 `COMPOSE_SMTP_HOST`、`COMPOSE_SMTP_PORT`、`SMTP_SECURITY`、认证和发信地址，并在隔离收件箱验收。启用模型前配置可信端点、模型标识、输入输出单价和每用户及全局预算，先验证低额度请求与超时回退。向量服务仅接收许可范围内的岗位文本。

注册口令按真实客户端限频。Compose 的 Web 与 API 使用专用 `web-proxy` 网络，默认子网 `172.30.224.0/28`、Web 代理地址 `172.30.224.2`，自动分配地址范围为 `172.30.224.8/29`。固定代理地址必须在子网内且在自动分配范围外，避免 API 先启动占用 Web 地址而导致 `Address already in use`。Uvicorn 仅信任该代理与回环地址。若与宿主网络冲突，同步修改 `COMPOSE_PROXY_SUBNET`、`COMPOSE_PROXY_IP_RANGE`、`COMPOSE_WEB_PROXY_IP`、`COMPOSE_TRUSTED_PROXY_IPS`，不要用 `*` 信任公网请求。若宿主还有一层反代，须核对实际网络路径，将这层代理的确切地址加入可信链，并正确转发 X-Forwarded-For；不可信客户端不能通过伪造此头改变限频身份。Vite 开发代理也转发真实客户端地址，以支持局域网多设备。
4. 为招聘来源保存许可和来源登记，复核 JD 存储、展示、嵌入的授权范围。先手动导入验证同一岗位新增和增量，再设置定时授权 Feed。只有入口目录时，`verified_open_jobs` 可以为零。
5. 确认告警、加密备份、文件保留周期和隐私说明。邀请测试时使用独立身份和数据，反馈收集通过站内入口。

## 启动与烟测

本机开发使用 README 的 `mail-test` Profile。联调示例使用独立 Compose 项目，环境文件须预先配置。

```bash
docker compose -p careeragent-staging --env-file .env.staging config --quiet
docker compose -p careeragent-staging --env-file .env.staging up -d --build --wait
docker compose -p careeragent-staging --env-file .env.staging exec -T api python -m app.release_check
docker compose -p careeragent-staging --env-file .env.staging ps
```

从实际访问地址确认 `/health/live`、`/health/ready` 和 `/api/v1/status` 返回 200。登录后核对正式域名 Cookie 和返回地址，运行一次有来源的研究，确认 SSE 可重连，报告引用能打开，Worker 和 Scheduler 都在运行。同时检查岗位更新通知、邮件及后台运行告警。发布前检查命令返回非零代表数据库、Redis、对象桶、迁移版本或 Checkpoint 表有问题。配置了 SMTP 和模型还需要业务烟测。

持续监测就绪、错误率和 P95 延迟。根据后台运行概览跟踪研究排队超过 5 分钟、最近来源同步失败和账户清理重试。使用 `X-Request-ID`、`run_id` 和 `task_id` 定位故障。反向代理的访问日志只记录路径、状态和请求 ID，保留期限由部署方配置。

## 成对备份

在维护窗口关闭入口写入，暂停 API、Worker 与 Scheduler 的写入后生成同一时点的 PostgreSQL 和专用对象桶备份。保留迁移版本、镜像版本、备份生成时间和校验信息。备份写入访问受限的加密目录，保留至多 30 天，适用于业务数据与对象历史版本。

PostgreSQL 采用完整逻辑备份，包含业务和 LangGraph Checkpoint Schema。通过容器内文件和 `docker compose cp` 传出，避免旧版 PowerShell 对二进制重定向的编码改写。

```bash
# 使用当前项目的 Compose 项目名和环境文件
docker compose exec -T postgres pg_dump -U careeragent -Fc -f /tmp/careeragent.dump careeragent
docker compose cp postgres:/tmp/careeragent.dump /protected/backup/careeragent.dump
```

在宿主机 `backend/` 运行对象备份，注入源端 S3 配置。目标目录应尚未创建，工具会写入对象内容、键、MIME 类型和 SHA-256 清单。应一并保护整个目录。

```bash
uv run --locked python -m app.object_backup backup /protected/backup/objects
```

## 隔离恢复

1. 起独立恢复环境。创建空 PostgreSQL 数据库和空对象桶，使用仅对恢复环境有效的配置。先恢复 PostgreSQL，再将业务版本升级到计划启动的代码版本。检查迁移头、Checkpoint 和 pgvector。
2. 为对象恢复命令注入目标端 S3 配置。它会在上传前检查所有对象的 SHA-256，并要求目标桶为空。部分上传失败时，先核查原因，再使用新的空桶重试。

   ```bash
   # 在恢复项目替换数据库名和文件路径
   docker compose cp /protected/backup/careeragent.dump postgres:/tmp/restore.dump
   docker compose exec -T postgres pg_restore -U careeragent --exit-on-error -d careeragent_recovery /tmp/restore.dump
   # 在宿主机 backend/ 下
   uv run --locked python -m app.object_backup restore /protected/backup/objects --bucket careeragent-recovery
   ```

3. 为恢复环境使用空的专用 Redis 命名空间。由 Scheduler 从 PostgreSQL 恢复未完成的研究和待投递任务。检查同一 `run_id` 的 SSE 序列、研究报告、原本获授权的岗位快照，以及恢复账户的私有文件读取。
4. 核对备份时点之后已受理的删除请求。使用部署侧受限删除台账或连续恢复记录定位需要再次清除的账户与对象，先完成清除再开放入口。缺少可核对记录时保留恢复环境隔离状态。开发环境默认没有部署侧删除台账。

## 回滚

先保全故障版本的数据库和对象。回滚到兼容的上一版本部署定义及镜像，重启 API、Web、Scheduler 和 Worker，再检查就绪、邮箱入口、研究恢复和私有数据权限。迁移需回退时先在独立恢复环境验证兼容性。执行阶段 09 的数据库回退会移除运营审计与删除回执表，存在未完成删除请求时迁移会拒绝回退。发生数据不兼容时，恢复经过验证的成对备份，并执行上述删除重放与复核。
