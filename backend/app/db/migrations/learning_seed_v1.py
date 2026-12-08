"""Initial editorial curriculum. Keep this migration input immutable."""

from datetime import UTC, datetime
from uuid import NAMESPACE_URL, uuid5

from sqlalchemy import MetaData, Table
from sqlalchemy.engine import Connection

# code, name, category, aliases, prerequisites, concept, analogy, practice, interview
CURRICULUM = (
    (
        "git",
        "Git",
        "工程工具",
        (),
        (),
        "提交记录的是文件树和父提交，分支是可移动的引用。",
        "分支像给一条历史时间线贴上可移动的书签。",
        "创建两个分支对同一行做不同修改，解决合并冲突并检查提交图。",
        "在共享分支上如何撤销已发布的提交？",
    ),
    (
        "network",
        "计算机网络",
        "计算机基础",
        ("HTTP", "TCP/IP", "网络协议"),
        (),
        "应用协议定义消息语义，传输协议处理连接与数据交付。"
        "区分 DNS、TCP、TLS 和 HTTP 各自失败的信号。",
        "一次网购需要地址、运输和订单规则，各层负责不同环节。",
        "用浏览器网络面板观察一次请求，记录域名、状态码和耗时，定位一处失败。",
        "如何区分连接超时与服务器返回 504？",
    ),
    (
        "structures",
        "数据结构",
        "计算机基础",
        ("数据结构与算法", "算法基础", "DSA"),
        (),
        "从访问、插入、删除的模式选择结构，用时间和空间复杂度比较取舍。",
        "检索顺序与增删频率决定你应该用目录还是按名称索引。",
        "用数组和哈希表计算同一组词频，记录输入规模和时间开销。",
        "哈希表平均与最坏查询复杂度有什么区别？",
    ),
    (
        "python",
        "Python",
        "编程语言",
        ("Python3", "Python 3"),
        (),
        "掌握集合、迭代、异常和模块，使用隔离环境管理依赖。",
        "生成器像按需取件的传送带，每次只产生下一项。",
        "写一个逐行读取日志并统计错误类型的脚本，测试空文件和坏行。",
        "列表推导式和生成器表达式如何影响内存？",
    ),
    (
        "testing",
        "软件测试",
        "工程工具",
        ("单元测试", "pytest", "unittest"),
        (),
        "先明确可观察的行为，再用正常、边界和失败输入验证。区分单元和集成测试。",
        "单测检查每个零件，集成测试检查零件组合后是否能工作。",
        "为一个输入校验函数加成功、越界、空值三类用例。",
        "什么样的测试值得用真实数据库运行？",
    ),
    (
        "sql",
        "SQL",
        "数据系统",
        (),
        (),
        "查询用集合、连接与聚合表达需求。连接条件的放置会改变外连接结果。",
        "把两张表想成两个清单，连接是按同一标识把条目并排对齐。",
        "建订单与客户小表，分别统计无订单客户、每位客户订单量和重复记录。",
        "为什么把右表筛选条件放进 WHERE 可能让 LEFT JOIN 丢行？",
    ),
    (
        "postgres",
        "PostgreSQL",
        "数据系统",
        ("Postgres", "PgSQL"),
        ("sql",),
        "使用事务和约束保持数据一致，通过 EXPLAIN 比较扫描与索引选择。",
        "索引像目录，能缩短查找时间，却也要随内容更新。",
        "对同一条筛选语句比较添加索引前后的计划，记录行数估计和实际耗时。",
        "为什么建了索引，优化器仍会选择顺序扫描？",
    ),
    (
        "mysql",
        "MySQL",
        "数据系统",
        (),
        ("sql",),
        "围绕 InnoDB 理解索引、事务隔离和锁，观察查询计划而非假定索引一定有效。",
        "事务为一组写操作划定可一起完成或撤回的边界。",
        "创建复合索引，比较有无首列条件时的 EXPLAIN。",
        "复合索引列序如何影响常用查询？",
    ),
    (
        "redis",
        "Redis",
        "数据系统",
        (),
        ("network",),
        "从访问模式选择 Redis 数据类型，通过 TTL、缓存更新策略和持久化控制风险。",
        "缓存像前台速查簿，便于快速找条目，但要决定何时与主记录同步。",
        "为本地缓存实现 TTL，比较命中、过期与主数据更新后的行为。",
        "更新数据库后应如何处理已经写入的缓存？",
    ),
    (
        "linux",
        "Linux",
        "工程工具",
        ("GNU/Linux", "Linux 系统"),
        (),
        "理解进程、权限、文件描述符和信号，使用可观察信息定位运行故障。",
        "进程可以想成独立的执行单元，文件描述符是它手里的入口号码。",
        "启动本地进程，查看其退出状态和日志，用普通终止信号停止它。",
        "某进程无法写日志时，你怎样区分路径和权限问题？",
    ),
    (
        "docker",
        "Docker",
        "工程工具",
        ("容器化",),
        ("linux", "network"),
        "镜像定义文件层，容器是镜像的运行实例。卷用于跨容器生命周期持久化。",
        "镜像像可复用的模板，容器像从该模板启动的一次运行。",
        "打包一个本机示例服务，重建容器并比较使用卷前后的数据保留情况。",
        "容器重建后为什么挂载目录的数据还在？",
    ),
    (
        "kubernetes",
        "Kubernetes",
        "工程工具",
        ("K8s",),
        ("docker",),
        "控制循环根据期望状态管理工作负载，Service 为变化中的 Pod 提供稳定访问。",
        "部署声明是一张排班表，控制器会在人员缺席时补足数量。",
        "在本地集群部署两个副本，删除一个 Pod，观察替换与就绪状态。",
        "Readiness 和 Liveness 探针的作用有何不同？",
    ),
    (
        "javascript",
        "JavaScript",
        "编程语言",
        ("ECMAScript", "JS"),
        (),
        "掌握作用域、闭包、对象与异步控制流，能判断微任务与同步代码的顺序。",
        "事件循环像单窗口办事队列，当前工作完成后再处理达到条件的回调。",
        "给同步代码、Promise 和定时器分别打日志，先预测再验证输出顺序。",
        "什么情况下闭包会延长对象的生命周期？",
    ),
    (
        "typescript",
        "TypeScript",
        "编程语言",
        ("TS",),
        ("javascript",),
        "静态类型帮助发现接口错误，窄化将联合类型收束到安全分支，运行时输入仍需校验。",
        "类型像接口的说明书，外部收到的货物仍需验收。",
        "用可辨识联合表示加载、成功和失败，编写穷尽检查。",
        "为什么给网络响应写类型断言不能完成运行时校验？",
    ),
    (
        "vue",
        "Vue",
        "前端开发",
        ("Vue.js", "Vue 3", "Vue3"),
        ("javascript",),
        "响应式状态触发更新，用计算属性表达派生值，并明确 props 与事件的边界。",
        "计算属性像由源单元格推导的公式。",
        "实现带筛选、加载和空状态的小列表，比较 computed 与 watch 的用途。",
        "计算属性适合承担网络请求等副作用吗？",
    ),
    (
        "react",
        "React",
        "前端开发",
        ("React.js", "ReactJS"),
        ("javascript",),
        "组件根据 props 与 state 渲染，副作用用于同步外部系统，稳定 key 用于列表身份。",
        "同一份组件可以像可重复使用的表单模板接收不同数据。",
        "实现可筛选的列表，用稳定标识渲染，观察重排后表单状态是否正确。",
        "用数组下标作为 key 在什么情况下会出错？",
    ),
    (
        "nodejs",
        "Node.js",
        "后端开发",
        ("NodeJS",),
        ("javascript", "network"),
        "理解事件循环、异步 I/O 与阻塞计算对延迟的影响。",
        "等待磁盘的时间可以处理其他请求，但长时间计算会占住主线程。",
        "比较普通异步请求与包含阻塞计算的本地接口延迟。",
        "异步函数是否意味着 CPU 计算会移到另一线程？",
    ),
    (
        "fastapi",
        "FastAPI",
        "后端开发",
        (),
        ("python", "network", "testing"),
        "通过类型和 Schema 校验请求，用依赖注入集中处理会话和资源，保证错误响应可解释。",
        "接口签名说明入口规格，校验是实际进门时的检查。",
        "写一个分页读取接口，测试正常、边界和无权限响应。",
        "什么时候应该用同步数据库驱动而不是在异步函数里直接调用它？",
    ),
    (
        "java",
        "Java",
        "编程语言",
        ("Java SE", "JVM"),
        (),
        "掌握集合、泛型、异常与资源管理，并能区分语言和 JVM 运行机制。",
        "泛型像容器的类型标签，编译器据此验证取放操作。",
        "实现按用户编号归组的记录处理，处理重复键和输入错误。",
        "受检异常和运行时异常如何影响接口设计？",
    ),
    (
        "go",
        "Go",
        "编程语言",
        ("Golang",),
        (),
        "使用明确的错误返回、接口与可取消的并发操作管理服务生命周期。",
        "context 像跨任务传递的停止通知。",
        "并行处理一批本地数据，为任务添加超时，并确认取消后协程退出。",
        "取消 context 后，为什么工作协程仍可能继续运行？",
    ),
    (
        "cpp",
        "C++",
        "编程语言",
        ("C plus plus",),
        ("structures",),
        "用对象生命周期管理资源，明确所有权、移动、引用及其有效期。",
        "资源的拥有者像借书人，离开作用域时负责归还。",
        "用 RAII 包装一个本地资源，测试异常路径也会释放它。",
        "unique_ptr 与 shared_ptr 的所有权和成本有何区别？",
    ),
    (
        "rust",
        "Rust",
        "编程语言",
        (),
        ("structures",),
        "所有权和借用限制别名与可变性，Result 表达可恢复错误。",
        "所有权像手里持有的钥匙，借用只是在限定期限内使用。",
        "编写解析函数返回 Result，观察引用被用于所有者离开作用域时的编译提示。",
        "为什么可变借用通常要求排他？",
    ),
    (
        "pytorch",
        "PyTorch",
        "机器学习",
        (),
        ("python",),
        "理解张量形状、自动微分与训练、验证模式的区别。",
        "张量像可按多维坐标访问的表格，维度顺序决定运算含义。",
        "训练一个小分类模型，记录训练与验证损失并检查输入形状。",
        "model.eval() 和禁用梯度有什么区别？",
    ),
    (
        "agent",
        "LLM Agent",
        "机器学习",
        ("大模型应用", "智能体", "Agent 框架", "LLM 应用开发"),
        ("python", "network"),
        "把模型决策限制在结构化输入和授权工具内，用证据核查及预算控制输出。",
        "Agent 的工具清单像权限明确的工具箱，流程要检查每次可用的工具。",
        "实现一个只读资料问答流程，为工具参数、来源引用和失败降级写测试。",
        "为什么工具权限不能由模型自己修改？",
    ),
    (
        "langgraph",
        "LangGraph",
        "机器学习",
        (),
        ("agent",),
        "将节点、条件边和持久化状态分开，副作用用幂等标记保证恢复安全。",
        "检查点像保存进度后重新打开的工作记录。",
        "构建两个只读节点，模拟第二节点中断，验证重启能从检查点继续。",
        "检查点能否替代外部副作用的幂等约束？",
    ),
    (
        "kafka",
        "Kafka",
        "数据系统",
        ("Apache Kafka",),
        ("network",),
        "消息按分区保存和排序，消费者组通过 offset 跟踪进度。",
        "分区像多条独立队列，各自有顺序。",
        "用本地主题发送相同键的消息，比较消费和重启时的偏移行为。",
        "分区内有序为何不等于整个主题全局有序？",
    ),
    (
        "observability",
        "可观测性",
        "工程工具",
        ("OpenTelemetry", "链路追踪", "Observability"),
        ("network",),
        "日志记录离散事件，指标显示聚合趋势，追踪关联一次请求的跨组件执行。",
        "指标提示哪里拥堵，追踪展示一次通行经过哪些环节。",
        "为本地请求关联请求号与两个执行跨度，然后定位故意加入的慢操作。",
        "链路监控中如何避免记录私有请求正文？",
    ),
)

LINKS = {
    "python": ("Python 官方教程", "https://docs.python.org/3/tutorial/", "Python", "en"),
    "testing": ("unittest 文档", "https://docs.python.org/3/library/unittest.html", "Python", "en"),
    "sql": ("SQL 教程", "https://www.postgresql.org/docs/16/tutorial-sql.html", "PostgreSQL", "en"),
    "postgres": (
        "理解 EXPLAIN",
        "https://www.postgresql.org/docs/current/using-explain.html",
        "PostgreSQL",
        "en",
    ),
    "mysql": (
        "MySQL 8.4 教程",
        "https://dev.mysql.com/doc/refman/8.4/en/tutorial.html",
        "MySQL",
        "en",
    ),
    "redis": ("Redis 数据类型", "https://redis.io/docs/latest/develop/data-types/", "Redis", "en"),
    "network": (
        "HTTP 概述",
        "https://developer.mozilla.org/zh-CN/docs/Web/HTTP/Guides/Overview",
        "MDN",
        "zh-CN",
    ),
    "docker": ("Docker Learn", "https://docs.docker.com/learn/", "Docker", "en"),
    "kubernetes": (
        "Kubernetes 基础",
        "https://kubernetes.io/zh-cn/docs/tutorials/kubernetes-basics/",
        "Kubernetes",
        "zh-CN",
    ),
    "javascript": (
        "JavaScript 指南",
        "https://developer.mozilla.org/en-US/docs/Web/JavaScript/Guide",
        "MDN",
        "en",
    ),
    "typescript": (
        "TypeScript 类型窄化",
        "https://www.typescriptlang.org/docs/handbook/2/narrowing.html",
        "TypeScript",
        "en",
    ),
    "vue": (
        "Vue 响应式基础",
        "https://vuejs.org/guide/essentials/reactivity-fundamentals.html",
        "Vue",
        "en",
    ),
    "react": ("React 快速入门", "https://react.dev/learn", "React", "en"),
    "nodejs": (
        "Node.js 事件循环",
        "https://nodejs.org/learn/asynchronous-work/event-loop-timers-and-nexttick",
        "Node.js",
        "en",
    ),
    "fastapi": ("FastAPI 教程", "https://fastapi.tiangolo.com/tutorial/", "FastAPI", "en"),
    "java": ("Java 学习指南", "https://dev.java/learn/", "Dev.java", "en"),
    "go": ("Go 入门", "https://go.dev/doc/tutorial/getting-started", "Go", "en"),
    "rust": ("Rust 官方书", "https://doc.rust-lang.org/book/", "Rust", "en"),
    "pytorch": (
        "PyTorch 基础教程",
        "https://docs.pytorch.org/tutorials/beginner/basics/intro.html",
        "PyTorch",
        "en",
    ),
    "langgraph": (
        "LangGraph 概览",
        "https://docs.langchain.com/oss/python/langgraph/overview",
        "LangChain",
        "en",
    ),
    "kafka": ("Apache Kafka 文档", "https://kafka.apache.org/documentation/", "Apache Kafka", "en"),
    "git": ("Pro Git 中文版", "https://git-scm.com/book/zh/v2", "Pro Git", "zh-CN"),
    "observability": (
        "OpenTelemetry 可观测性导论",
        "https://opentelemetry.io/docs/concepts/observability-primer/",
        "OpenTelemetry",
        "en",
    ),
}

QUIZZES = {
    "python": (
        "逐行处理很大的文本文件时，哪种方式通常更节省内存？",
        ["先在内存保存所有行", "迭代文件对象逐行处理", "复制一份完整文件内容到列表"],
        1,
        "逐行迭代避免同时构造整份文件的行列表。",
    ),
    "sql": (
        "要保留没有订单的客户，查询应优先使用哪种连接？",
        ["以客户为左表做 LEFT JOIN", "以客户为左表做 INNER JOIN", "对订单做 CROSS JOIN"],
        0,
        "左外连接保留左表中没有匹配行的客户。",
    ),
    "redis": (
        "只希望缓存键存在 30 秒，哪种方法最直接？",
        ["重复读取键", "定时重启服务", "为键设置 TTL"],
        2,
        "过期时间用于限制缓存条目的存活时间。",
    ),
    "docker": (
        "容器重建后仍需保留本地数据库数据，应该使用什么？",
        ["卷或适当的绑定挂载", "仅容器可写层", "只给镜像换一个标签"],
        0,
        "卷将持久数据的生命周期与单个容器分离。",
    ),
    "network": (
        "客户端收到 HTTP 404 时，能确认什么？",
        ["DNS 一定失败", "收到了表示目标资源未找到的 HTTP 响应", "连接一定没有建立"],
        1,
        "收到状态码表明已获得 HTTP 响应，不能据此确定后端资源为何缺失。",
    ),
    "langgraph": (
        "节点恢复可能再次调用有副作用的服务，最合适的保护是什么？",
        ["仅延长网络超时", "增加一个调试日志", "使用持久幂等键和唯一性约束"],
        2,
        "检查点保存图状态，幂等键和约束保护外部副作用。",
    ),
}


def identifier(code: str):
    return uuid5(NAMESPACE_URL, f"careeragent:learning:v1:{code}")


def insert_defaults(connection: Connection) -> None:
    metadata = MetaData()
    table = {
        name: Table(name, metadata, autoload_with=connection)
        for name in (
            "skills",
            "skill_prerequisites",
            "learning_resources",
            "skill_resources",
            "practice_questions",
        )
    }
    connection.execute(
        table["skills"].insert(),
        [
            {
                "id": identifier(code),
                "code": code,
                "name": name,
                "category": category,
                "aliases": list(aliases),
                "guide": {
                    "summary": concept,
                    "analogy": analogy,
                    "example": practice,
                    "goals": [f"说明 {name} 的工作边界与适用场景", "完成实操并记录一次验证结果"],
                    "interview": interview,
                    "minutes": 60 if not dependencies else 90,
                },
            }
            for (
                code,
                name,
                category,
                aliases,
                dependencies,
                concept,
                analogy,
                practice,
                interview,
            ) in CURRICULUM
        ],
    )
    connection.execute(
        table["skill_prerequisites"].insert(),
        [
            {
                "skill_id": identifier(code),
                "prerequisite_skill_id": identifier(parent),
            }
            for code, _, _, _, parents, *_ in CURRICULUM
            for parent in parents
        ],
    )
    connection.execute(
        table["learning_resources"].insert(),
        [
            {
                "id": identifier(f"resource:{code}"),
                "title": title,
                "url": url,
                "provider": provider,
                "resource_type": "documentation",
                "language": language,
                "review_status": "approved",
                "last_checked_at": datetime(2026, 11, 28, tzinfo=UTC),
            }
            for code, (title, url, provider, language) in LINKS.items()
        ],
    )
    connection.execute(
        table["skill_resources"].insert(),
        [
            {
                "skill_id": identifier(code),
                "resource_id": identifier(f"resource:{code}"),
            }
            for code in LINKS
        ],
    )
    questions = [
        {
            "id": identifier(f"quiz:{code}"),
            "skill_id": identifier(code),
            "question_type": "single_choice",
            "prompt": prompt,
            "options": options,
            "answer_key": key,
            "explanation": rationale,
            "review_status": "approved",
        }
        for code, (prompt, options, key, rationale) in QUIZZES.items()
    ]
    questions.extend(
        {
            "id": identifier(f"open:{code}"),
            "skill_id": identifier(code),
            "question_type": "short_answer",
            "prompt": interview,
            "options": [],
            "answer_key": None,
            "explanation": (
                "请按概念、例子和边界组织答案，并结合实操自行核对。开放题不自动判定通过。"
            ),
            "review_status": "approved",
        }
        for code, *_, interview in CURRICULUM
    )
    connection.execute(table["practice_questions"].insert(), questions)
