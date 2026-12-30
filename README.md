# HypothesisLab 个人部署版

在个人电脑上用浏览器审查实验方案。FastAPI 提供中文网页和本地接口，项目、资料片段、方案版本、审查记录和实验反馈存放在部署机器上。首次使用可以直接做规则预审，不需要模型、云端密钥或 Windows 运行器。

## 网页工作台与 Agent 评测

[在线工作台](https://hypothesislab-ruimin.sprysouffle9.chatgpt.site/) · [评测中心](https://hypothesislab-ruimin.sprysouffle9.chatgpt.site/#evaluation) · [网页源码与测试](web-workbench/README.md) · [评测方法与实测记录](web-workbench/EVALUATION.md)

网页工作台使用托管身份和 D1 保存个人工作区。访客可运行 12 例合成回归，浏览 60 份跨任务方案以及三轮对比实测。参见[评测集、架构对比和复现实验](docs/agent-study.md)。登录后自动恢复项目和评测历史，付费评测使用当前标签页的个人密钥。网页工作台与下文的 Python 个人部署版各自保存数据，互不读取账户和凭据。

## 从 Agent 开发角度阅读

[运行机制与评测](docs/agent-engineering.md) · [工具调用](app/agent.py) · [任务认领与引用核验](app/review.py) · [合成用例与结果](benchmarks/results/) · [故障测试](tests/test_agent.py)

[MCP 演示与对照评测](docs/agent-evaluation.md) · [真实工具路径](benchmarks/live_tools.py) · [独立标注表](benchmarks/blank.csv)

选择本地 Qwen，保存方案后可切换直接审查、工具取证、MCP 本地取证或四项定向核查。两种工具模式按视角依次执行，可选择参考上游版本的人工处理说明。展开审查页的「执行记录」可按视角查看操作、耗时、用量、拒绝与重试，并下载 JSON。模型输出与规则补检分开标注。云端服务沿用直接审查，工具取证只在本机执行。

## 已准备好本地组件的 Windows 工作区

如果本机已有 `.local/pginstall` 和 `.local/ollama`，在仓库根目录使用以下命令。脚本启动本机 PostgreSQL、pgvector、Ollama 以及 FastAPI，审查任务由内置线程执行。浏览器打开 [个人工作台](http://127.0.0.1:8000/)，右上角选择已安装的 Qwen。按 Ctrl+C 关闭。本机组件、密码和模型不随 Git 分发。新克隆请按下面的快速启动或 Compose 方式部署。

```powershell
.\.venv\Scripts\python.exe run_personal.py
```

传入 `--check` 只检查服务、模型清单和数据库，随后停止。独立工作区存放在 `.local/workspace`，与基础模式和 Compose 的数据分开。停止后备份整个工作区，包括数据库口令。请勿将 .local 目录上传到 GitHub。

## 快速启动

在仓库根目录用 PowerShell 执行以下命令。已验证的 Python 版本为 3.12。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --no-proxy-headers
```

打开 [个人工作台](http://127.0.0.1:8000/)。按 Ctrl+C 停止。下次从同一目录执行最后一条命令即可。macOS 和 Linux 可将解释器路径改为 `.venv/bin/python`。如需检查服务和本地项目库，请访问 [健康检查](http://127.0.0.1:8000/health)。这个接口不检查模型推理和向量库。

## 第一次审查

1. 新建项目，填写研究目标，可随项目上传文档。单个文件最多 8 MiB，正文最多 18 万字。PDF 需要可提取的文字，限 150 页。扫描件请先做 OCR。
2. 在方案页填写研究问题、研究假设、任务类型、数据来源、基线与实验组、评价指标。保存后得到一个版本。
3. 选择「规则预审」，启动四视角审查。例如在数据划分中写入「先对全量数据标准化，再划分训练集和测试集」，查看预处理风险及引用。规则只识别特定写法与字段缺失，未提示风险仍需人工核查。
4. 对照证据编辑建议，预览改动并确认生成新版本。实验完成后，在「实验探索与反馈」选择实际执行的版本，登记指标和结果。回到报告页导出 Markdown。

## 使用 DeepSeek 云端审查

本地规则仍是默认审查方式。使用云端时，工作台只在后端读取凭据。请使用对应服务签发的令牌，两个服务不会互相重试。

| 服务 | 配置命令 | 服务端凭据 |
| --- | --- | --- |
| 北邮网关 `https://myai.bupt.edu.cn/llm-gw/v1` | `python configure_deepseek.py --bupt` | `BUPT_API_KEY` |
| DeepSeek 官方 | `python configure_deepseek.py` | `DEEPSEEK_API_KEY` |

1. 在项目目录运行相应命令，通过隐藏输入录入密钥。命令更新 Git 忽略的 .env 文件，保留已有的数据库密码和另一服务的凭据。北邮模式会设置 `DEEPSEEK_BASE_URL`，默认请求 `deepseek-v4.1-flash-1214`。若校方给出的 ID 不同，使用 `python configure_deepseek.py --bupt --model 模型ID`。进程环境变量优先。Compose 部署更新后执行 `docker compose up -d --build --force-recreate web worker`。
2. 运行 `python configure_deepseek.py --check` 或在模型面板点击「检测连接」。该操作只请求当前服务的 `/models`。401 表示当前请求未通过鉴权，身份验证通过后才能核对服务实际列出的模型。不可将密钥、网关原始错误信息或展开的 Compose 配置发给他人。
3. 选择模型并保存方案。北邮模式在本地记录中使用 `bupt/` 前缀区分来源，向 `/chat/completions` 发请求时去掉此前缀。核对服务名称与发送范围后再确认，项目检索片段默认不发送。四个视角分别请求模型，重试也可能消耗额度。切换服务或模型后，需创建新审查。
4. 北邮模式只汇总实际返回的 token 数，不按官方单价估算费用。审查额度以校方记录为准。

**数据范围**　默认仅发送当前版本填写的方案字段，包括用户主动粘贴或填入字段的文件名与摘录。勾选附带检索片段后，系统在本机检索，每个视角另发最多三段及来源编号。不会自动上传原始附件。请先确认拥有外发权限并移除敏感内容。结果由本机检查结构及引文，仍需人工复核。重试沿用原任务保存的快照和片段。

## 选择模型与检索方式

| 需要的功能 | 本机准备 |
| --- | --- |
| 规则预审、关键词检索、版本比较、反馈、报告 | 仅 Python 环境及项目依赖。规则预审只检查方案字段 |
| 使用 DeepSeek 审查 | 有效 API 密钥和网络，可选本机关键词检索或向量检索 |
| 仅用本地模型审查方案 | 本机启动 Ollama，下载 Qwen2.5 1.5B、3B、7B 中的一款 |
| 语义检索、结合资料的模型审查 | 启动 Ollama，安装 BGE-M3 并连接支持 pgvector 的 PostgreSQL。模型审查还需 Qwen |

可在网页模型面板按需下载。首次下载需要网络和足够的磁盘空间。未连接 Ollama 时仍可使用默认规则。资料库可加入内置科研资料，配置完成后，导入资料会在后台构建向量索引，检索时补齐缺失的片段。若已选 Qwen 且项目有资料，请先配置完整检索环境。未配置时可主动切回规则预审。

原生启动时 Ollama 默认地址为 `http://127.0.0.1:11434`。如已有 PostgreSQL，在启动服务的终端设置 `HYPOTHESISLAB_VECTOR_DSN` 指向个人专用数据库，预先安装并启用 vector 扩展或授予相应初始化权限。向量连接由进程环境变量提供。

## 分析实验数据

进入「实验探索与反馈」，确认执行的方案版本。下载[配对数据样表](app/static/example.csv)，在导入区选择文件。检查预览中的编号及分组，选择指标、实验设计、取值类型、预期方向和失败处理方式，再点击「分析并保存」。支持 CSV 和单表 XLSX，文件上限 4 MiB、20,000 行。公式需先转换为值，带前导零的编号请在 Excel 中设为文本。

| 格式 | 字段 |
| --- | --- |
| 配对宽表 | `unit_id,A,B`，可加 `replicate_id,metric,status` |
| 通用长表 | `unit_id,arm,replicate_id,metric,value,status`。必填列为 `unit_id,arm,value`，arm 取 A 或 B |
| 中文表头 | 支持「单位编号、组别、重复编号、指标、数值、状态」或「单位编号、对照组、实验组」 |

A 为对照，B 为实验。失败行标记 `failed`，正常行填 `ok`。默认拒绝存在失败的记录，明确选择按零计分后才纳入。相同单位同组多次运行先取均值。重复键、缺少配对或独立组编号重叠会阻止计算。相同版本、文件哈希与参数的重复提交复用原记录。

页面显示分组汇总、B−A、95% 区间、双侧检验、均值图和分布图。点击「带入反馈并人工判断」，选择支持、反驳或暂不确定。报告将保留该版本的假设、分析 ID、样本量、软件版本及判断。样表为合成数据，12 对观测的均值差为 32/12。详见[分析与部署说明](docs/operations.md)。

## 可选的 Docker Compose 部署

Windows 用户如需把模型和容器数据留在 D 盘，请先阅读 [D 盘部署说明](docs/windows-docker.md)。通用配置与该配置的模型挂载不同。

[Linux 五服务验收记录](https://github.com/Renee959/HypothesisLab-Personal/actions/runs/51960275395)包含 Redis 队列、SSE、容器重建以及独立库恢复。私有仓库的 Actions 页面可以手动运行 Compose acceptance。

使用 Docker Compose 和 Python 3。在仓库根目录执行，先停止占用 8000 端口的其他实例。

```sh
python init_env.py
docker compose up -d --build
docker compose ps
```

访问同一工作台地址。初始化脚本只在 .env 不存在时生成数据库密码。保留该文件，勿提交或随意重新生成。Compose 内的 Ollama 使用独立的模型卷，可在网页中下载或手动执行以下命令。

```sh
docker compose exec ollama ollama pull bge-m3
docker compose exec ollama ollama pull qwen2.5:3b
```

通过 `docker compose logs --tail 100 web` 排查启动问题。用 `docker compose down` 停止并保留数据卷。避免使用删除卷的参数。

## 数据与边界

- 单人使用，无多用户鉴权。仅监听本机回环端口，请勿直接公开到局域网或公网。工作台与接口同源，不需要连接公开演示站点。云端审查由用户选择并确认，规则和本地模型路径不调用 DeepSeek。
- 原生项目库默认为 `data/hypothesislab.sqlite3`，可用 `HYPOTHESISLAB_DB` 指定路径。程序保存解析后的片段，请自行保管原件。先停止服务再备份数据目录。
- Compose 使用 PostgreSQL 作为业务主库，vectors 卷现在同时保存业务记录和向量索引。models 卷保存模型。旧 workspace 卷保留为迁移来源。两种方式默认数据独立，已有 SQLite 需按[迁移步骤](docs/operations.md)导入。
- 原生默认后台线程，Compose 使用 Celery + Redis。审查通过 SSE 刷新状态，断流时自动查询快照。请运行一个 Web 实例。完整[技术设计](docs/architecture.md)中还包含长期规划。

## 验证

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

默认覆盖文档解析、项目隔离、规则预审、引文校验、失败重试、修订、反馈和报告。部分测试使用模型或检索替身。在具备独立测试数据库、向量连接和 BGE-M3 的原生环境中设置 `HYPOTHESISLAB_TEST_LIVE_RAG=1` 可启用真实向量检索测试。

### 可选的真实 DeepSeek 测试

运行 `python tests/live_deepseek.py --confirm-billable`（需使用安装好依赖的 Python 解释器）。脚本创建临时项目，只发送脚本中合成的分类方案，分别调用四个视角，检查报告后清理临时数据。鉴权失败时停止。默认单元测试不会发起付费请求。

实测脚本只在显式追加 `--retry-one-timeout` 时，才会对唯一超时的视角再发起一次请求，额外消耗额度。正常网页审查始终保留人工确认重试。北邮 Flash 请求的输出预算为 6,144 tokens，单次读取超时 225 秒。服务响应超时后可能仍有计费，先查看网关记录再决定是否重试。
