# 国内计算机岗位采集

**当前范围（2026-12-04）**：仅采集校园招聘与明确分类的学生实习。两轮补采后当前目录1,837条、28家公司；最新新增18家公司523条，并移除8个空公司筛选项。公司列表按会话内实际校招数量动态生成，规则和本轮明细见[COMPANY_CATALOGUE.md](COMPANY_CATALOGUE.md)。之前1,141条无法确认记录已实际删除或压缩为历史存根。分类证据及清理流程以 [CAMPUS_CATALOGUE.md](CAMPUS_CATALOGUE.md) 为准。下文社招数量属于历史批次，不代表当前目录；旧社招文件禁止重新导入。

本轮覆盖 FR-03、FR-04、FR-05、FR-06、FR-17。采集官方公开招聘页面及其正常页面请求的公开接口，保留职位来源、实际观察时间和 JD 文本快照。只收录能确认工作地点在中国内地的技术岗位。NVIDIA 等海外公司的海外岗位不收录。

城市筛选提供全部城市、北京、上海、广州、深圳、杭州；更多筛选提供公司下拉。全部城市仍可显示其他已确认的国内城市。主栏移除招聘类型，接口与旧的已保存搜索继续兼容该条件。

## 本轮结果

<!-- collection-summary:start -->
本轮去重筛选结果：**948 条，29 家公司**。包含已有岗位的更新，并非全部为新岗位。

| 公司 | 本轮岗位 | 招聘入口 |
| --- | ---: | --- |
| 字节跳动 | 2 | [官方入口](https://jobs.bytedance.com/experienced/position) |
| 美团 | 75 | [官方入口](https://zhaopin.meituan.com/web/position) |
| 快手 | 10 | [官方入口](https://zhaopin.kuaishou.cn/recruit/e/#/official/social/) |
| 京东 | 0 | [官方入口](https://zhaopin.jd.com/) |
| 小米 | 100 | [官方入口](https://hr.xiaomi.com/) |
| 月之暗面 | 38 | [官方入口](https://careers.kimi.com/social) |
| 智谱 | 32 | [官方入口](https://www.zhipuai.cn/zh/joinus) |
| 拼多多 | 2 | [官方入口](https://careers.pddglobalhr.com/) |
| 小红书 | 100 | [官方入口](https://job.xiaohongshu.com/social/position) |
| 米哈游 | 100 | [官方入口](https://jobs.mihoyo.com/) |
| MiniMax | 3 | [官方入口](https://www.minimax.io/careers) |
| 携程 | 4 | [官方入口](https://careers.trip.com/) |
| 哔哩哔哩 | 1 | [官方入口](https://jobs.bilibili.com/) |
| NVIDIA | 0 | [官方入口](https://nvidia.wd5.myworkdayjobs.com/NVIDIAExternalCareerSite) |
| 腾讯 | 99 | [官方入口](https://careers.tencent.com/) |
| 华为 | 0 | [官方入口](https://career.huawei.com/reccampportal/portal5/index.html) |
| 大疆 | 93 | [官方入口](https://careers.dji.com/zh-CN/) |
| 影石 | 2 | [官方入口](https://www.insta360.com/cn/jobs) |
| 拓竹科技 | 41 | [官方入口](https://bambulab.jobs.feishu.cn/) |
| 富途 | 20 | [官方入口](https://join.futunn.com/jobs?type=social) |
| 网易 | 42 | [官方入口](https://hr.163.com/) |
| SHEIN | 62 | [官方入口](https://careers.shein.cn/Professionals) |
| 小鹏汽车 | 7 | [官方入口](https://xiaopeng.jobs.feishu.cn/index/position/list) |
| 小马智行 | 5 | [官方入口](https://www.pony.ai/careers) |
| 文远知行 | 20 | [官方入口](https://www.weride.ai/careers) |
| 汇丰科技 | 1 | [官方入口](https://www.hsbc.com/careers/find-a-job) |
| 阿里云 | 6 | [官方入口](https://careers.aliyun.com/) |
| 淘天集团 | 5 | [官方入口](https://talent.taotian.com/) |
| 蚂蚁集团 | 4 | [官方入口](https://talent.antgroup.com/) |
| 深度求索 | 19 | [官方入口](https://talent.deepseek.com/) |
| 宇树科技 | 25 | [官方入口](https://unitree.zhiye.com/social/jobs) |
| 海康威视 | 30 | [官方入口](https://talent.hikvision.com/) |

<!-- collection-summary:end -->

这些数量是本轮实际取得的样本，不代表企业全量招聘规模。脚本设有分页、时间和每家公司采集数量限制；官网反爬、登录、页面变动或正文未公开时，记录失败，不构造 JD。网易当前使用可直接读取具体职位的招聘官网公开 JSON 接口作为来源链接。

京东的本轮访问流程跳转登录；NVIDIA Workday 页面未完成列表加载，公开查询返回 HTTP 400；均未导入新岗位。华为沿用已有收录记录，本轮没有重复导入岗位方向页。招聘入口目录与实际岗位列表分开展示。

## 本机重新采集

### 大厂增量补充（2026-12-03）

本轮只补充字节跳动、华为、美团、京东，不扩展小厂。`frontend/scripts/large-employers.mjs` 读取各官网正常匿名列表请求及正文；字节通过官网自身分页处理程序读取后续页，华为采用新版社招列表及页面实际请求头，美团统一首尾页大小避免跳过第1页第11～50条，京东采用官网公开POST查询及首页使用的 `job-info-detail?requementId=` 详情入口。旧京东路径跳转登录，不代表其公开岗位列表必须登录。

本轮实际取得字节跳动300条、华为300条、美团300条、京东139条合格候选，共1,039条，包含已有岗位更新，不代表企业全量。每家公司上限300，字节另设100页上限；京东围绕开发、算法、测试、架构、运维、数据检索。地点仅采信职位元数据，无法确认内地城市、正文过短及非技术职称不导入；不把官网显示总量当成本站收录量。各条目保留官方详情URL、原文和实际观察时间，沿用受控CLI及成员共享边界去重入库。具体云端增量和验收见ACCEPTANCE.md。

先按 README 安装 Node 依赖及 Playwright Chromium。在 `frontend/` 执行：

```powershell
# 可省略公司条件，依次处理已实现的官方来源。
$env:CAREERAGENT_COMPANIES='腾讯,字节跳动,美团,网易'
$env:CAREERAGENT_JOBS_PER_COMPANY='100'
node scripts/collect-china-jobs.mjs
```

结果写入忽略目录 `.collection/jobs.json`，每家公司另存 `companies/` 记录；主文件通过锁和原子替换合并，避免并发采集覆盖结果。采集失败不刷新旧记录的核验时间。列表缺少正文时打开原始详情页；Moka 加密接口不做解密，改读正常页面中公开渲染的内容。

已实现来源包含原生 JSON、飞书、Moka、北森及网页详情。`scripts/employers.mjs` 保存目标招聘入口；`scripts/china-job-rules.mjs` 管理技术岗位与国内地点规则。

## 受控导入

在 `backend/` 使用运行环境配置执行：

```powershell
uv run python -m app.import_official_jobs ../.collection/jobs.json --owner admin@careeragent.example.com
```

云端由受信任服务器操作者使用受保护的运行环境执行同一模块，指定已验证的管理员邮箱。模块通过现有 `import_job` 服务与独立 `official-link:` 去重空间保存官方岗位，校验管理员状态、资源归属和结构化 DTO，按来源链接幂等更新。按 2026-12-02 新要求向登录成员共享经核对的官方版本，不匿名公开；普通个人导入仍隔离。每条记录独立提交，中断后可重新执行。

成员历史和研究引用受共享版本下界约束，不开放此前的私人批注。普通导入同一个官方 URL 不得更新共享实体，遇到旧映射时建立私有副本。本轮已有 1,098 个云端官方岗位经来源、标题、企业和当前正文哈希核对后共享，保留原岗位 UUID；各用户收藏、投递和个人档案保持独立。

新鲜的实际观察记录可标注开放，并以观察时间计时；超过一天的旧采集文件可以导入原文，但不会自动获得新的核验时间。未来时间会在写入前拒绝。超过 14 天的核验由既有规则显示待核验，管理员仍可批量手动标注或检查来源链接。

`--retire` 只接收经过复核的排除清单，按管理员、来源和原职位名称共同匹配，从默认列表隐藏；保留岗位 ID、收藏、投递、历史快照及审计。本轮排除人力发展、项目管理等不符合计算机技术岗位范围的 5 条记录。

解析器升级为 `jd-rules-v4`，支持工作要求、技术要求、我们在找谁、括号标题、编号紧邻标题等官方写法，保留原文。未单列任职条件的来源保留正文并按信息不足处理，不生成官方未披露的条件。修正小鹏飞书列表入口拼接的 7 个详情链接，复用岗位 ID 并记录新快照与审计。

采集数据、数据库、对象原件和真实登录资料不进入 GitHub 源码仓库。云端没有启用浏览器定时采集器；本轮为实际手动触发的增量采集。
