# HypothesisLab

**实验方案审查与证据追溯工作台 · Experiment review with traceable evidence**

[中文](#中文) · [English](#english) · [工作台 / Workspace](https://hypothesislab-ruimin.sprysouffle9.chatgpt.site/) · [ResNet Demo](https://hypothesislab-ruimin.sprysouffle9.chatgpt.site/resnet.html) · [评测 / Evaluation](https://hypothesislab-ruimin.sprysouffle9.chatgpt.site/#evaluation)

## 中文

HypothesisLab 帮助研究者在实验开始前检查设计，在实验结束后把结果关联到实际执行的方案版本。每条审查意见都可以回到相关的方案字段或资料片段。研究者可以核对引文、处理分歧、预览改动，并导出保留原始意见和处理记录的 Markdown 报告。

### 用 ResNet 看一次完整审查

**普通网络 18 层的错误率为 27.94%，ResNet 34 层为 25.03%。这 2.91 个百分点的差异，能全部归因于残差连接吗？**

1. 打开 [ResNet 演示](https://hypothesislab-ruimin.sprysouffle9.chatgpt.site/resnet.html)，在「项目概览」点击待处理风险，查看方法与复现两个视角的判断。
2. 在「实验探索与反馈」切换对照。固定 34 层时，错误率从 28.54% 降至 25.03%，相差 **3.51 个百分点**。固定 18 层时只相差 **0.06 个百分点**。
3. 点击「填入反馈表单」，核对后保存，再到「审计报告」导出记录。

数据取自 He 等人的 [Deep Residual Learning for Image Recognition，表 2](https://arxiv.org/pdf/1512.03385#page=5)。跨深度归因错误由演示草稿引入。演示预置审查意见，差值计算、证据复核和报告导出在浏览器内完成。无需登录或密钥，刷新即可重置，演示数据与个人工作区隔离。

### 审查如何进行

| 环节 | 处理方式 |
| --- | --- |
| 方案与资料 | 上传研究资料，记录假设、数据划分、对照组、指标和运行设置。每次修改保留版本。 |
| 四视角审查 | 方法视角检查对照与归因，数据视角检查泄漏与独立性，指标视角检查统计口径与选择性汇报，复现视角检查配置、随机性和资源条件。 |
| 证据与裁决 | 核验引文能否在来源中逐字找到。合并同一风险的重复意见，保留分歧。引文是否支持判断由研究者复核。 |
| 增量复审 | 结合父版本、字段变化、引用材料和人工决定选择重查范围。必要时可全部重查。 |
| 实验反馈 | 将实际结果关联到方案版本和风险，记录支持、反驳或暂不确定，导出审计报告。 |

### 选择运行方式

| | [在线工作台](https://hypothesislab-ruimin.sprysouffle9.chatgpt.site/) | [Python 个人部署](docs/personal-setup.zh-CN.md) |
| --- | --- | --- |
| 适用场景 | 快速试用、个人账户跨设备访问 | 本机资料处理、本地模型与工具实验 |
| 审查 | 浏览器规则预审，登录后可使用个人 DeepSeek 密钥 | 规则预审、Ollama 中的 Qwen2.5、可选 DeepSeek |
| 检索 | BM25、领域概念匹配、排名融合与特征重排 | 关键词检索，可启用 BGE-M3、PostgreSQL 和 pgvector 混合检索 |
| 数据 | 访客数据仅存当前页面，登录后自动保存至个人工作区 | 默认 SQLite，Compose 使用 PostgreSQL、Celery 和 Redis |

两种部署的数据互相独立。在线版使用个人密钥时，站点后端将审查字段和获准的资料片段转发给模型服务。请先移除敏感内容。个人部署版面向单用户，无账户鉴权，请保持本机回环监听。

### 本地启动

在已安装 Git 和 Python 3.12 的环境中执行。首次规则预审无需模型、数据库服务或 API Key。

```sh
git clone https://github.com/Renee959/HypothesisLab-Personal.git
cd HypothesisLab-Personal
python -m venv .venv
```

Windows PowerShell

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --no-proxy-headers
```

macOS / Linux

```sh
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --no-proxy-headers
```

打开 [本地工作台](http://127.0.0.1:8000/)，用 Ctrl+C 停止服务。需要向量检索、模型配置或容器部署时，可查阅[完整使用指南](docs/personal-setup.zh-CN.md)、[Windows 部署](docs/windows-docker.md)和[数据迁移与备份](docs/operations.md)。

### 如何判断改动是否有效

[评测中心](https://hypothesislab-ruimin.sprysouffle9.chatgpt.site/#evaluation)提供 12 例规则回归、20 份四视角审查实测，以及 60 份跨任务合成方案。三组数据的任务和计分方式不同。

四视角实测使用相同的合成输入和模型，每版运行一次。v2 在 80 项判断中有 20 项解析失败，v4 全部完成。在双方都完成的 **60 项判断** 上，误报从 39 项降到 2 项，F1 从 45.07% 升至 94.12%。v4 同时调整了职责说明、回复格式和输出上限。该结果仅描述这批开发样例，仍需独立真人标注和真实研究任务验证。

[评测口径与局限](web-workbench/EVALUATION.md) · [实验复现说明](docs/agent-study.md) · [原始记录](benchmarks/results/) · [Agent 工具与执行机制](docs/agent-engineering.md)

---

## English

HypothesisLab helps researchers review an experiment before running it and connect the resulting observations to the exact plan version they used. Inspect a finding against the source text, decide how to handle conflicting advice, preview a revision, and export a Markdown report with the decision history. The workbench interface is in Chinese.

### Try the ResNet walkthrough

A plain 18-layer network has a 27.94% error rate, while a 34-layer ResNet has a 25.03% error rate. **Can the entire 2.91 percentage point difference be attributed to residual connections?**

1. Open the [ResNet demo](https://hypothesislab-ruimin.sprysouffle9.chatgpt.site/resnet.html). Select the pending risk under **项目概览** (Project overview) to compare the two reviewers’ recommendations.
2. Under **实验探索与反馈** (Experiments and feedback), hold depth constant. At 34 layers the error rate falls from 28.54% to 25.03%, a **3.51 percentage point** difference. At 18 layers the gap is **0.06 percentage points**.
3. Select **填入反馈表单** (Fill feedback form), verify the values, and save. Export the record from **审计报告** (Audit report).

The figures come from [Table 2 of He et al., Deep Residual Learning for Image Recognition](https://arxiv.org/pdf/1512.03385#page=5). The demo introduces the flawed causal claim in a sample draft. Review comments are preloaded. Comparisons, evidence review and report generation run in the browser. No sign-in or key is required. Reloading resets the demo without touching your personal workspace.

### Review workflow

| Stage | What happens |
| --- | --- |
| Plan | Attach research materials and version the hypothesis, data split, comparisons, metrics and training settings. |
| Review | Four reviewers check attribution and controls, data leakage and independence, metric validity and selective reporting, and reproducibility. |
| Verify | The system checks exact quotations, groups duplicate findings and retains disagreements. The researcher decides whether a quotation supports a claim. |
| Revise | Changes to fields, evidence and earlier decisions determine which reviews run again. A full rerun is also available. |
| Follow up | Link observations to the executed version and relevant risks. Record whether the evidence supports, contradicts or leaves the hypothesis unresolved. |

### Run options

| | [Hosted workspace](https://hypothesislab-ruimin.sprysouffle9.chatgpt.site/) | [Python deployment](docs/personal-setup.zh-CN.md) |
| --- | --- | --- |
| Review | Browser rules or a personal DeepSeek key after sign-in | Rules, local Qwen2.5 via Ollama, or optional DeepSeek |
| Retrieval | BM25, domain concept matching, rank fusion and feature-based reranking | Keyword search with optional BGE-M3 and pgvector hybrid retrieval |
| Storage | Guest state stays on the page. Signed-in workspaces sync to the account. | SQLite by default. Compose uses PostgreSQL, Celery and Redis. |

The deployments have separate data stores. Cloud review sends plan fields and approved excerpts to the selected provider. Remove sensitive content first. The Python service is single-user and has no account authentication. Keep it bound to loopback.

### Quick start

Use Python 3.12 and Git. The first rule-based review needs no model, external database or API key.

```sh
git clone https://github.com/Renee959/HypothesisLab-Personal.git
cd HypothesisLab-Personal
python -m venv .venv
```

Activate the environment with `.\.venv\Scripts\Activate.ps1` in PowerShell or `source .venv/bin/activate` in Bash. Then run the following commands.

```sh
python -m pip install -r requirements.txt
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --no-proxy-headers
```

Visit the [local workspace](http://127.0.0.1:8000/). Stop it with Ctrl+C.

For the optional five-service deployment, stop the local server and run `python init_env.py` followed by `docker compose up -d --build`. Keep the generated `.env` private. To add local models, run `docker compose exec ollama ollama pull qwen2.5:3b` and `docker compose exec ollama ollama pull bge-m3`.

### Evaluation and reproducibility

The [evaluation center](https://hypothesislab-ruimin.sprysouffle9.chatgpt.site/#evaluation) separates 12 rule regression cases, a 20-plan review experiment and a 60-plan cross-domain synthetic dataset. They measure different tasks.

In the 20-plan experiment, each version ran once on the same model and inputs. Of 80 decisions, 20 failed to parse under v2 and all completed under v4. On the **60 decisions completed by both versions**, false positives fell from 39 to 2 and F1 rose from 45.07% to 94.12%. Role instructions, response format and the output limit changed together. These are development results on synthetic examples. Independent human labels and real research tasks are still needed.

Run the offline checks with the Python environment active and Node.js 22.17 or newer installed.

```sh
python -m unittest discover -s tests -v
python -m benchmarks.review_probe --compare
cd web-workbench
npm test
```

### Code map · 代码导航

| Location | Purpose |
| --- | --- |
| [app/review.py](app/review.py) · [app/agent.py](app/agent.py) | Review orchestration, tool use and citation checks · 审查编排与引文核验 |
| [app/vector_rag.py](app/vector_rag.py) · [app/context.py](app/context.py) | Retrieval, reranking and scoped memory · 混合检索与记忆失效 |
| [web-workbench/](web-workbench/README.md) | Hosted interface, Worker and browser tests · 在线工作台 |
| [benchmarks/](benchmarks/) · [results/](benchmarks/results/) | Reproducible probes and recorded outcomes · 评测与实测记录 |
| [docs/](docs/) · [evaluation notes](web-workbench/EVALUATION.md) | Architecture, operations and evaluation limits · 设计、部署与评测边界 |
