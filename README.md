# HypothesisLab 个人部署版

在个人电脑上用浏览器审查实验方案。FastAPI 提供中文网页和本地接口，项目、资料片段、方案版本、审查记录和实验反馈存放在部署机器上。首次使用可以直接做规则预审，不需要模型、云端密钥或 Windows 运行器。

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

## 选择模型与检索方式

| 需要的功能 | 本机准备 |
| --- | --- |
| 规则预审、关键词检索、版本比较、反馈、报告 | 仅 Python 环境及项目依赖。规则预审只检查方案字段 |
| 仅针对方案使用模型审查 | 本机启动 Ollama，下载 Qwen2.5 1.5B、3B、7B 中的一款 |
| 语义检索、结合资料的模型审查 | 启动 Ollama，安装 BGE-M3 并连接支持 pgvector 的 PostgreSQL。模型审查还需 Qwen |

可在网页模型面板按需下载。首次下载需要网络和足够的磁盘空间。未连接 Ollama 时仍可使用默认规则。资料库可加入内置科研资料，向量索引在首次需要检索时生成。若已选 Qwen 且项目有资料，请先配置完整检索环境。未配置时可主动切回规则预审。

原生启动时 Ollama 默认地址为 `http://127.0.0.1:11434`。如已有 PostgreSQL，在启动服务的终端设置 `HYPOTHESISLAB_VECTOR_DSN` 指向个人专用数据库，预先安装并启用 vector 扩展或授予相应初始化权限。原生启动只读取进程环境变量。

## 可选的 Docker Compose 部署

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

- 单人使用，无多用户鉴权。仅监听本机回环端口，请勿直接公开到局域网或公网。工作台与接口同源，不需要连接公开演示站点。当前代码没有 DeepSeek 调用。
- 原生项目库默认为 `data/hypothesislab.sqlite3`，可用 `HYPOTHESISLAB_DB` 指定路径。程序保存解析后的片段，请自行保管原件。先停止服务再备份数据目录。
- Compose 分别用 workspace、vectors、models 卷持久化项目库、PostgreSQL 向量索引与模型。两种启动方式的数据默认独立。切换部署方式不会自动迁移项目。
- 首版使用进程内后台线程执行审查，网页轮询状态。请保持单个服务进程。PostgreSQL 当前仅负责向量索引。主库迁移、独立任务进程、SSE 与统计分析属于[后续技术设计](docs/architecture.md)。

## 验证

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

默认覆盖文档解析、项目隔离、规则预审、引文校验、失败重试、修订、反馈和报告。部分测试使用模型或检索替身。在具备独立测试数据库、向量连接和 BGE-M3 的原生环境中设置 `HYPOTHESISLAB_TEST_LIVE_RAG=1` 可启用真实向量检索测试。
