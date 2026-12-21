# 个人部署与结果分析手册

## 部署模式

| 配置 | 原生基础模式 | 原生 PostgreSQL | Docker Compose |
| --- | --- | --- | --- |
| 主库 | SQLite | HYPOTHESISLAB_DATABASE_DSN | postgres 服务 |
| 向量 | 可选 | HYPOTHESISLAB_VECTOR_DSN | 同一 PostgreSQL 的 vector 扩展 |
| 审查调度 | 进程内线程 | 默认线程，可接独立 worker | Celery worker + Redis |
| 图表 | 本地 ECharts 与 Plotly | 同左 | 同左 |

原生服务从进程环境读取 DSN 和队列配置。若指定 PostgreSQL，连接失败会报错，不会悄悄切换为空 SQLite。原生独立调度模式同时设置 HYPOTHESISLAB_DATABASE_DSN、HYPOTHESISLAB_BROKER，确保 Web 和 worker 进程的环境一致。启动服务前安装 requirements.txt。Windows 可使用以下命令启动独立消费者。

```powershell
.\.venv\Scripts\python.exe -m celery -A app.jobs:queue worker --pool=solo --loglevel=WARNING
```

检查 /health 返回的 storage 和 queue。Compose 的预期值为 postgres、celery。健康检查只验证主库和模式，仍需通过一次审查验证实际消费能力。可使用 `docker compose exec worker python -m celery -A app.jobs:queue inspect ping` 和 `docker compose logs --tail 100 worker`。如旧版本的 .env 中已经设置了密码，务必保留。首次启动需要联网获取镜像，模型独立下载。

## 迁移已有工作台

1. 让现有审查全部结束，停止旧服务并备份整个 data 目录或 workspace 卷。迁移仅接受没有排队中或运行中任务的源库。目标 PostgreSQL 必须为空业务库。
2. 若升级自旧 Compose，保留原项目名、数据卷、数据库密码，在仓库根目录执行下列命令。只有旧 workspace 卷内确实存在该文件才需迁移。新建项目直接按照 README 启动。

```sh
docker compose stop web worker
docker compose up -d postgres redis
docker compose run --rm --build --no-deps web python -m app.migrate /srv/data/hypothesislab.sqlite3
docker compose up -d --build
```

3. 若从本机原生 SQLite 导入原生 PostgreSQL，在本机设置 HYPOTHESISLAB_DATABASE_DSN，并在根目录运行 `python -m app.migrate data/hypothesislab.sqlite3`。直接导入 Compose 也可从宿主机以只读方式挂载源目录，例如在前一步的 run 参数中增加 `-v ./data:/source:ro` 并将源路径改为 `/source/hypothesislab.sqlite3`。
4. 核对输出行数、项目、审查、反馈和报告。源库以只读方式打开，复制和行数核对在一个目标事务中完成。失败时保留源库，排查后再试。不要用删除卷解决目标非空。若回退到迁移前的 SQLite，之后写入 PostgreSQL 的内容不会自动同步回来。
5. 分离主库和向量库时，为每套主库分配单独的向量库。已有向量命中时复用，缺漏项随本机检索补齐。备份 PostgreSQL 请覆盖业务表和向量表，单独保护原始文件及 .env。

## 任务与隐私

审查事务先写入四个视角。Redis 消息仅用于唤醒消费者或传递待索引项目编号。消费者从数据库认领任务，并使用认领标识写回，避免过期任务覆盖新结果。每 10 秒重新检查待处理审查。任务在 360 秒后可恢复，已发出的云端请求若状态未知则需要人工确认重试。Redis 不可用时数据库保留待审查步骤。导入索引失败时，检索可以补建。文件预览和统计使用 FastAPI 的工作线程，在当前请求内完成。

浏览器通过 /api/runs/{rid}/events 订阅 SSE 快照。进度只包含视角、状态和尝试次数。重连读取当前状态，终态后关闭。下载、网页关闭或切换项目均不修改历史实验数据。云端审查仅按已经确认的范围使用方案及检索片段。统计表、图表和分析文件均在部署机器上处理。

## 分析方法和限制

- 宽表按 A、B 拆成长表。长表按指标筛选，通过单位号和重复号逐条核对配对关系。未指定重复编号时按同组同单位仅一条观测处理。失败行须保留编号，不能用缺行代表失败。
- 每个独立单位等权。配对组以单位为整体重采样，独立组各自重采样。固定种子 42，2,000 次百分位 Bootstrap，区间对应 B−A 的原始单位。比例输入为 0 至 1，同时展示百分点差。基线为零时相对差为空。
- 连续或比例值采用双侧配对 t 或 Welch t 检验。原始二分类每单位每组只允许一个 0 或 1，采用精确 McNemar 或 Fisher 检验。组内单位少于 5 时仅提供描述统计。此阈值属于展示规则，不代表样本量充足。无变异时不强行计算 t 检验。
- 均值图使用全部有效单位。箱线图最多展示各组按编号排序的前 500 个单位。表格和推断计算仍使用全部。图表脚本均由工作台本地提供，ECharts 授权文件随代码分发。
- 不支持自动推断簇结构、复杂抽样、多重比较校正或因果关系。多个次要指标需单独审阅。若独立单位、检验前提或失败计分存在疑问，保留原始数据与分析参数并标记暂不确定。
