# HypothesisLab 方案 B｜Python 科研智能体平台技术设计

**设计状态**　目标架构。当前个人版的交付范围以 [README](../README.md) 为准。
**代码基线**　HypothesisLab 主仓库 `f72bb4e`。
**实施范围**　六页工作台、项目与文件、四视角审查、证据检索、人工修订、实验结果分析、报告及部署。本文中的目标接口、表结构和配置用于开发设计，尚未部署。

## 01　核心选择

建议把首个完整版本做成**单个 FastAPI 应用、独立任务进程、一个 PostgreSQL 主库**。由数据库记录任务事实、版本和证据，Celery 负责调度，Redis 只传递短消息。首期选自定义状态机，保留四个职责固定的审查任务。只有出现跨多轮工具调用、动态分支和长期人工中断时，再评估 LangGraph。

这里首先需要决定的是计算发生在哪里。用户打开网页时，浏览器、部署 FastAPI 的机器和运行模型的机器可能完全不同。

| 使用方式 | 资料实际位置 | 模型运行位置 | 适用范围 |
| --- | --- | --- | --- |
| 已有纯网页工作台 | 使用者浏览器 IndexedDB | 浏览器内推理或规则 | 保留免安装入口和现有公开演示 |
| B 个人部署 | 使用者电脑上的 PostgreSQL 和文件卷 | 同一台设备的 Ollama | 需要本机处理、完整 Python 分析和私有知识库的用户 |
| B 团队部署 | 课题组管理的服务端数据库和文件存储 | 课题组服务器或明确配置的推理节点 | 多人共享、跨设备访问、集中排队和备份 |

**此前“模型跑在每位访问者电脑上”的要求仍然成立。** 默认不改变现有公开站点。若同时要求公网访问、每人本地推理且无需安装任何服务，就继续提供纯网页模式。服务器上的 Celery 无法直接调用访客的 localhost。混合方式需要另做浏览器执行器，用户关闭网页后任务可能中断。个人 Compose 仍通过浏览器操作，但需要用户自行部署运行环境。团队模式必须在上传前明确显示资料存放位置，不能把服务器推理标为“在我的电脑上运行”。

### 1.1 逻辑架构

```mermaid
flowchart LR
  UI["六页工作台"] -->|HTTPS 同源| GW["网关 / 静态文件"]
  GW -->|REST 与 SSE| API["FastAPI"]
  API --> DB[("PostgreSQL + pgvector")]
  API --> FS["本地文件卷 / MinIO"]
  DB -->|读取待投递记录| D["Outbox 投递器"]
  D --> Q[("Redis")]
  Q --> W1["资料解析与向量化"]
  Q --> W2["审查与证据校验"]
  Q --> W3["统计分析与图表"]
  W1 --> FS
  W1 --> DB
  W1 --> EM["Ollama · BGE-M3"]
  W2 --> EM
  W2 --> DB
  W2 --> LLM["Ollama · Qwen"]
  W2 -.按次授权.-> CLOUD["可选 DeepSeek"]
  W3 --> DB
  W3 --> FS
  DB -->|可回放的进度记录| API
```

未安装 Mermaid 的阅读器可按下面的路径阅读。文件由 API 保存并登记，后台完成解析和建索引。启动审查时，API 固定版本和资料清单，Worker 检索证据并执行四项审查。每次进度变化写回数据库，浏览器通过 SSE 接收通知。用户确认后形成新版本，统计和反馈严格关联执行版本。

### 1.2 现有工程核查

| 代码位置 | 已有能力 | 方案 B 的改动 |
| --- | --- | --- |
| `app/static/app.js` | 六页导航、版本、风险清单、反馈、报告 | 提取运行模式、请求适配器和页面组件 |
| `browser-workspace.js`、`browser-review.js` | 浏览器数据层及本地规则 | 保留纯网页运行时，移植规则并测出差异 |
| `app/main.py` | FastAPI 路由、预检、修订预览、反馈、Markdown 报告 | 按领域拆路由，引入鉴权、事务、任务提交和 SSE |
| `app/domain.py` | Pydantic 方案、风险、决策和反馈结构 | 扩展审查策略、执行批次、分析请求与错误结构 |
| `app/store.py` | SQLite 业务表和事务 | 迁移到 PostgreSQL，分离仓储与业务逻辑 |
| `app/retrieval.py`、`knowledge.py` | 解析、分块、关键词排名、内置资料 | 保留纯函数，补文件版本、结构化表格和引用定位 |
| `app/vector_rag.py` | Ollama BGE-M3、1024 维校验、pgvector 缓存和融合排名 | 改为入库时异步建索引，检索不再建表或为全文补向量 |
| `app/review.py` | LocalReviewer、ground、group_findings、租约及线程 Worker | 复用证据规则与合并逻辑，将任务领取和恢复交给持久状态机 |
| `app/local_models.py` | 三档 Qwen、自定义本机模型、下载进度 | 按部署模式区分个人、共享服务与云端权限 |
| `compose.yaml` | PostgreSQL 17 + pgvector、Ollama | 补 API、迁移、Redis、投递器、Worker、网关和备份 |

**最先要修的五处不兼容**

1. 现网页用 HTTPS 或路径判断 hosted，HTTPS 部署后仍可能调用 `browserFetch`。必须用显式运行模式选择后端。
2. 现建项流程在浏览器模式提交 FormData，Python 的 `POST /api/projects` 接受 JSON。保留 JSON 建项，附件单独上传。
3. 现 `start()` 在返回 202 前执行检索，`VectorRAG.search()` 可能在线生成所有缺失向量。长耗时工作要移入任务队列。
4. 现 `ollama_url()` 只允许回环地址，容器内的 127.0.0.1 指向当前容器。团队部署须支持受控的内部服务名。主机白名单也要按部署环境配置。
5. Python 的 `static_findings()` 主要检查字段缺失，浏览器另有预处理、最优成绩、随机性等检查。直接切换会造成能力退化。先定跨端契约，再切换流量。

## 02　前端与 FastAPI

### 2.1 六页工作台的接入方式

第一期沿用现有 HTML、CSS 和 JavaScript。将现有 `hosted` 拆成三类信息，分别描述运行位置、服务能力和当前权限。由网关在入口提供固定的 `data-runtime="python"`。浏览器、Java、Python 入口各自显式声明，未知值报错，不能静默切换到空项目库。

```js
const runtime = document.documentElement.dataset.runtime;
async function transport(path, init = {}) {
  if (runtime === "browser" || runtime === "java") {
    const { browserFetch } = await import("./browser-workspace.js");
    return browserFetch(path, init);
  }
  if (runtime !== "python") throw new Error("工作台运行模式未配置");
  const headers = new Headers(init.headers);
  if (!["GET", "HEAD"].includes(init.method || "GET")) {
    headers.set("X-CSRF-Token", session.csrfToken);
  }
  return fetch("/api/v1" + path, {
    ...init, headers, credentials: "same-origin", redirect: "error"
  });
}
```

上述片段展示依赖方向，`session` 由登录初始化模块提供。保留旧入口时要同时修改入口 HTML 和适配器。不要只改脚本。新模式从 `GET /api/v1/config` 获取 storage_location、review_modes、embedding_ready、can_manage_models、limits、capabilities，按能力渲染按钮。

| 页面 | 页面状态与调用 | 关键交互 |
| --- | --- | --- |
| 项目概览 | 查询项目摘要、当前版本、待处理风险数、最近记录 | 首次进入显示建项表单，已建项则保留上次查看版本，待审查与零风险分开 |
| 研究资料库 | 上传原件、查看解析进度、搜索片段、查看引文 | 单文件失败只重试该文件。显示文件版本、页码、索引状态 |
| 方案审查 | 草稿 → 保存版本 → 预检 → 创建 run → 订阅进度 | 确认前不改原稿。切换项目时取消旧请求和事件订阅 |
| 证据关系 | 按 run_id、issue_id 加载证据，点击定位原文 | 列表和详情保留，按需增加关系图。返回时恢复选中行和筛选条件 |
| 实验探索与反馈 | 分离 target_version_id、compare_a、compare_b | 比较不改变结果归属。显示数据来源、样本数、异常记录和统计限制 |
| 审计报告 | 按执行版和来源审查读取冻结快照 | 显示哪些任务失败、是否降级、引用出处、版本差异及实测结果 |

先拆 `api/`、`state/`、`pages/`、`components/`。把 VersionPicker、EvidencePanel、IssueTable、JobProgress 提为独立组件。用 URL 保存 project、version、run、issue 的标识，未保存正文只进当前用户隔离的本地草稿。退出登录清理本地敏感缓存。并发编辑用 ETag 和 If-Match 处理，旧版写入返回 412，展示差异再提交。

### 2.2 Python 模块边界

```text
app/
  main.py                    创建应用、注册中间件和依赖
  api/v1/                    projects documents runs decisions analysis reports events
  domain/                    schemas policies workflow transitions
  services/                  ingest retrieval review revision analysis export
  providers/                 ollama deepseek rule_engine embeddings
  repositories/              pg_projects pg_runs pg_evidence pg_events
  workers/                   celery_app tasks dispatcher recovery
  storage/                   local s3
  static/                    保留现有六页，逐步拆分
migrations/                  Alembic 版本与历史数据迁移
tests/                       单元、契约、集成、浏览器、故障恢复
deploy/                      compose、网关、健康检查与环境变量模板
```

目录是目标结构。迁移期不能让 `app/domain.py` 与新建的同名包相互遮蔽。可以先使用 `app/core/`，待调用方迁完再重命名。接口层处理权限和输入，服务层定义事务与状态转换，仓储只处理 SQL。采用 psycopg 3 + psycopg_pool，Alembic 管理 DDL。普通同步数据库调用放在 FastAPI 的同步路由或线程池中，SSE 使用独立异步短查询。进程启动后各自建立连接池，避免把连接传入 fork 出来的进程。

### 2.3 接口契约

新接口统一挂在 `/api/v1`。表中路径省略该前缀。旧 `/api` 保留一层兼容适配，迁移时不把旧客户端直接指向改变了响应结构的新端点。

| 方法及相对路径 | 输入与结果 | 实现约束 |
| --- | --- | --- |
| GET /config、GET /session | 能力列表、用户和角色 | 不返回密钥及内网地址 |
| POST /projects | title、objective、description → 201 project | 建项和所有者成员关系同事务 |
| GET /projects/{pid} | 指定项目摘要、版本、资料清单 | 校验成员关系，明细分页 |
| POST /projects/{pid}/versions | content、parent_id → 201 version | 校验父版本归属，锁项目分配版本号 |
| GET /versions/{vid}/preflight | ready、blocked、warnings | 必填缺失可保存，不允许启动 |
| POST /projects/{pid}/documents | multipart file 或 JSON 摘录 → 202 document_id、job_id | 按 Content-Type 分派，共用同一入库服务 |
| GET /documents/{did}、DELETE /documents/{did} | 解析状态、片段、删除任务 | 删除后立即停止新检索，异步清理存储 |
| POST /projects/{pid}/search | q、mode、limit → hits | 返回 ranking、locator、source_id 和退化原因 |
| POST /versions/{vid}/runs | 请求号、模式、模型、检索策略 → 202 | 不在请求中跑检索或调用大模型 |
| GET /runs/{rid}、GET /runs/{rid}/events | 快照和事件流 | 快照含 last_seq，便于断线恢复 |
| POST /runs/{rid}/retry/{dimension}、POST /runs/{rid}/cancel | 重试单项或取消 | 校验状态，已完成项不能被重写 |
| PUT /runs/{rid}/issues/{iid}/decision | action、proposal_id、note、replacement | If-Match 校验决定版本，保留修改历史 |
| POST /runs/{rid}/preview、POST /runs/{rid}/revisions | selected → changes、token → 201 新版 | 同字段冲突或预览过期返回 409 |
| GET /projects/{pid}/compare | before、after → 字段差异 | 两版必须同项目 |
| POST /versions/{vid}/feedback | 指标、实测值、判断、说明、关联风险 | 只允许本版本或来源运行中的风险 |
| POST /versions/{vid}/experiments | 文件修订号、指标定义和行粒度 → 202 | CSV 解析和统计走后台 |
| POST /experiments/{eid}/analyses、GET /analyses/{aid} | 对照、方法、随机种子 → 任务或统计结果 | 保存分析配置与输入校验摘要 |
| GET /versions/{vid}/report | run_id、format → Markdown 或结构化数据 | 只包含指定执行版，避免混入同源其他分支 |
| GET /jobs/{jid}、GET /jobs/{jid}/events | 资料、模型、统计任务进度 | 与审查事件共用流协议 |

错误返回固定字段 `{code, message, fields, retriable, trace_id}`。400 对应格式错误，401 未登录，403 已知资源无操作权限，跨项目不可见资源统一 404，409 业务冲突，413 文件过大，422 字段或分析口径错误，429 配额不足，503 依赖不可用。前端根据 code 决定保留表单、提供重试还是要求重新确认。

```http
POST /api/v1/versions/v_102/runs
Content-Type: application/json

{"request_id":"review-20261221-0001","mode":"local","model":"qwen2.5:3b","retrieval":"hybrid","on_missing_index":"wait"}
```

```json
{"id":"r_103","version_id":"v_102","status":"queued","last_seq":1,
 "events_url":"/api/v1/runs/r_103/events"}
```

标识为便于阅读的缩写。服务端扩充现有 ReviewIn 后再接收这些新增参数。request_id 与版本唯一绑定，服务端对规范化请求体计算摘要。重复提交同一请求返回原 run，复用相同键却改变模型或模式返回 409。

## 03　PostgreSQL、文件与迁移

### 3.1 数据模型

保留旧 ID 为 text，新增记录使用服务端生成的随机 ID。时间统一 timestamptz，页面按时区展示。关系与约束放在列上，方案内容、模型参数、冻结上下文放 JSONB。所有项目内实体携带 project_id，使用复合外键约束跨表引用。

| 实体 | 关键字段 | 必须满足的条件 |
| --- | --- | --- |
| users、project_members | user_id、project_id、role | 同一项目内成员关系唯一，owner / editor / reviewer / viewer |
| projects、versions | title、objective、next_number；parent_id、source_run、content、changes、fingerprint | 项目内版本号唯一；确认后不可修改正文；相同修订只能生成一次 |
| documents、document_revisions | name、active_revision；sha256、storage_key、size、status、parser_version | 原件不可覆盖，同名不同摘要生成修订。旧资料仍可定位 |
| chunks、chunk_embeddings | revision_id、ordinal、locator、text、content_hash；model_revision、embedding | 片段版本固定，模型与内容版本必须匹配 |
| runs、run_documents | version_id、request_id、model、prompt_version、policy、last_seq；revision_id | 提交时冻结方案和资料范围；同请求号幂等 |
| steps、step_attempts | dimension、generation、status、claim、lease_until、attempt、context | 一次运行每个维度一条当前状态，历史尝试只追加 |
| findings、evidence | issue_key、proposal_id、field、category、judgment；source_id、quote、locator | 只存校验后的引文，记录当时版本及检索来源 |
| decisions、decision_history | proposal_id、action、note、replacement、revision、actor_id | 当前状态与审计记录同事务写入 |
| feedback、experiments | version_id、issue_id、observed、outcome；input_revision、unit、schema | 手填文字反馈与可统计的数值数据分开 |
| observations、analyses | experiment_id、arm、unit_id、replicate_id、metric、value；params、result、input_hash | 唯一观测键，保留分析方法和数据来源 |
| jobs、outbox、job_events | kind、status、last_seq；dedupe_key、payload、sent_at；job_id、seq、type、payload | 状态与事件原子提交。每个 run 关联一个 job，事件序号按 job 递增 |

建议以 jobs 为通用任务进度来源。runs 表中可通过视图投影 last_seq 和执行状态，避免双写。以下 SQL 为关键约束节选，依赖表需先按迁移顺序创建。

```sql
CREATE EXTENSION IF NOT EXISTS vector;
CREATE UNIQUE INDEX versions_number ON versions(project_id, number);
CREATE UNIQUE INDEX revision_once ON versions(source_run, fingerprint)
    WHERE source_run IS NOT NULL;
CREATE UNIQUE INDEX run_request ON runs(version_id, request_id);
CREATE UNIQUE INDEX run_one_active ON jobs(version_id)
    WHERE kind='review' AND status IN
    ('queued','waiting_index','retrieving','running','aggregating','cancel_requested');
CREATE UNIQUE INDEX step_dimension ON steps(run_id, dimension);
CREATE UNIQUE INDEX chunk_project_key ON chunks(project_id, id);
CREATE TABLE chunk_embeddings (
    project_id text NOT NULL, chunk_id text NOT NULL,
    model_revision text NOT NULL, input_hash text NOT NULL,
    embedding vector(1024) NOT NULL,
    PRIMARY KEY(project_id, chunk_id, model_revision),
    FOREIGN KEY(project_id, chunk_id) REFERENCES chunks(project_id, id)
      ON DELETE CASCADE
);
CREATE UNIQUE INDEX event_order ON job_events(job_id, seq);
CREATE UNIQUE INDEX outbox_once ON outbox(dedupe_key);
```

同一版本已存在其他活动运行时返回 409 和可恢复的 run_id，不把用户选择的新模型偷换成先前运行的模型。版本分配在事务中执行 `UPDATE projects SET next_number=next_number+1 WHERE id=%s RETURNING next_number-1`，计数器从 1 开始。所有外部调用都放到事务之外。

### 3.2 文件生命周期

1. API 校验编辑权限和配额，按流读取，逐块计算摘要并限制大小。沿用单文件 8 MiB、PDF 最多 150 页、正文 18 万字符和每份 350 片段的初始约束。分析表格另设行数和解压上限。
2. 文件先写临时位置，通过后生成随机对象键 `projects/{pid}/objects/{object_id}`。原始文件名仅作展示，不用于路径。核对后缀、真实内容、PDF 加密状态及 DOCX 解压大小，拒绝可执行内容。扫描 PDF 返回“未识别到文字”，不假设已有 OCR。
3. 本地存储用同卷原子重命名，MinIO 使用私有桶和不可覆盖对象键。先确认对象存在，再提交文档元数据和 outbox。如果数据库失败，定期回收超过宽限期且无数据库引用的孤儿对象。
4. 解析任务在独立进程设置时间、内存和目录限制。PDF 记录页号，DOCX 记录段落及表格编号，纯文本记录字符区间，CSV / TSV 另存表头与原始行号。文档检索副本和用于统计的原始表分开，不能拿压平空白的检索片段做数值计算。
5. 解析成功即开放关键词查询，向量建好再显示语义检索。索引状态按 received → parsing → text_ready → embedding → ready 推进，解析失败和向量失败分别记录。
6. 删除请求先禁用新检索和原件下载，检查未执行的模型任务并阻止继续发送已撤销资料。普通移出保留已有审查最小引文及来源状态。彻底删除必须同时处理引文、缓存、导出副本和备份保留期，并显示历史报告中的脱敏占位。

Storage 接口提供 put_stream、open、stat、delete；单机部署优先本地卷。多机 Worker 或需要共享持久对象时，再接 MinIO 的 S3 兼容接口。所有下载先做项目授权，必要时发放短时签名链接。上传约束参考 [OWASP 文件上传指南](https://cheatsheetseries.owasp.org/cheatsheets/File_Upload_Cheat_Sheet.html)。

### 3.3 三类历史数据的迁移

- **SQLite**　维护窗口停止旧线程 Worker 和旧库写入，生成可恢复备份。按项目、版本、文档、片段、运行、步骤、决定、反馈顺序复制。循环引用分两步回填。将旧 JSON 文本转换为 JSONB，处理 UTC 时间，保留历史 ID 和原来的 issue_id。旧版只存片段而缺原件的记录标记 original_missing，绝不伪造原件。
- **pgvector 缓存**　只有确认项目、片段文本、模型摘要和输入格式一致才复用。旧表只有模型名称时默认重建。索引重建失败不影响已迁移的正文。
- **浏览器 IndexedDB**　新增用户主动导出与导入向导，列明项目、附件和引文范围。包内包含 manifest、结构化记录、可用原件和摘要。先 dry-run，再导入新项目；旧 ID 映射表贯穿风险、决定和反馈。不要自动上传浏览器历史。
- **回滚**　先在目标库做只读核对，比较逐表计数、版本链、引文命中和报告关键字段。通过后才切换写入口。若切换后已有写入，先暂停并导出增量，逐笔回放验证后再回退。停止双写，保留旧库只读备份。

## 04　RAG 与 BGE-M3

### 4.1 离线入库

复用 parse_document、chunk_text、keyword_ranks、review_query 和 vector_literal。初始按当前每段 800 字、100 字重叠，尽量不跨页和标题切分。保留规范化文本与原始位置映射，避免规范化后的字符下标被误称为原件偏移。内置资料沿用 knowledge.py 中的对照、数据泄漏、评测、复现、结论范围等笔记和原始链接。

向量任务以 4 段为一批起步，将文件名和片段正文一并送入本地 Ollama。输入摘要必须包含文件名、文本、分块版本和模型版本。调用 [Ollama /api/embed](https://docs.ollama.com/api/embed) 时传文本数组，校验返回条数、向量 1024 维、各项有限、整向量非零。校验失败不写数据库。生产模型名称同时记录实际模型摘要，不能只依赖 latest。

同一资料允许新旧模型索引并存。新索引覆盖率达到 100% 并通过召回检查后切换 active_model_revision。切换失败退回旧指针。若未来模型向量维度变化，单独建表或分区迁移。

### 4.2 在线检索与证据冻结

依据四类问题构造查询，复用现有 QUERIES 字段映射。每个查询字段初始取前 700 个字符，另保存原文和截断标记。将四条查询一次向量化，先处理资料的可见性和版本，再分别做余弦排序与关键词排序。

```sql
-- psycopg 命名参数，eligible 的来源是已授权项目和本次冻结的资料版本
SELECT c.id, c.locator, c.text,
       e.embedding <=> %(query)s::vector AS distance
FROM chunk_embeddings e
JOIN chunks c ON (c.project_id,c.id)=(e.project_id,e.chunk_id)
JOIN run_documents rd ON rd.revision_id=c.revision_id AND rd.project_id=c.project_id
JOIN document_revisions dr ON dr.id=c.revision_id AND dr.project_id=c.project_id
WHERE rd.run_id=%(run)s AND e.project_id=%(project)s
  AND e.model_revision=%(model_revision)s AND dr.revoked_at IS NULL
ORDER BY e.embedding <=> %(query)s::vector, c.id
LIMIT 12;
```

先在项目范围内做精确检索。只有实测延迟超过目标才引入 HNSW，单独验证过滤后的召回率和执行计划。采用近似索引时内层按距离与 LIMIT 取候选，外层再稳定排序并补足结果。多项目混合索引特别要检查过滤后候选不足的问题。详见 [pgvector 检索与过滤](https://github.com/pgvector/pgvector#filtering)。

**复用当前加权 RRF 排序。** 四视角审查各取向量前 12、关键词前 8，排名从 1 开始，未命中该路计零分。按下式合并同一 chunk_id，按分数降序、ID 升序，取前 4。手动搜索默认返回 6 条。现有关键词检索使用研究术语扩展与自定义排序，不将其标为已部署的 BM25。

```text
RRF = 1 / (20 + vector_rank) + 0.8 / (20 + keyword_rank)
```

新增加邻接重叠去重和单文档配额，候选不足时回填。少量资料沿用 Python 排序，大项目采用 PostgreSQL 分词候选或预生成的中英文术语倒排表，保留现有跨语言术语扩展。每次检索记录查询版本、两路排名、融合分数、实际发送文本与截断范围。RRF 分数只表示排序，不能显示为模型置信度。

| 情况 | 行为 |
| --- | --- |
| 未上传资料 | 使用方案原文审查，显示未使用外部证据 |
| 有资料但向量未完成 | 根据请求选择等待、仅关键词或中止，默认等待并允许取消 |
| BGE-M3 不可用 | 仅在允许降级时走关键词，报告记载检索模式和未索引数量 |
| 无可靠候选 | 返回空证据，保留信息不足提示，不硬塞无关文段 |
| 引文不在实际传入文本中 | 丢弃该引文。若再无有效证据，降低判断等级并清空替换内容 |

### 4.3 证据闭环

每个视角只接收该项目授权范围内的方案字段和召回片段。构建 `plan:字段名` 与 `doc:片段ID` 两类来源。保留文本和定位，模型只能返回来源 ID 以及逐字短引。后端执行以下校验。

1. source_id 必须出现在本次冻结的上下文中，quote 为实际模型输入原文的连续子串，长度 1～240 字。来源、文件名、URL 和页码从服务器取回。
2. 缺证据时改为 insufficient。若只有通用文献，没有方案原文，不得标记 confirmed。引用只证明原文存在，证据是否足以支持推论仍需人复核。
3. 证据页按 issue → proposal → source → revision 查询，历史定位不指向最新版文件。保存时校验 actor 对项目仍有权限，禁止跨项目引用。

## 05　四视角 Agent 与模型接入

### 5.1 为什么选状态机

当前需求是固定的四类审查，每项输入输出都可定义，用户需要看到部分失败并重试。用 Python 领域函数和数据库事务就能表达。四个任务可共享一个 Qwen 实例，逻辑独立，不要求四份模型权重。Celery 负责任务送达，不负责决定研究结论。若以后引入 LangGraph，只替换编排层，保留运行快照、证据校验和决策服务。

| 维度 | 主查询字段 | 核心输出与限制 |
| --- | --- | --- |
| method 方法 | question、hypothesis、comparison、controls | 可检验性、基线、对照、混杂、消融与因果归因范围 |
| data 数据 | dataset、split、task_type | 样本覆盖、代表性、标签、分区、重复风险。未见明细不得声称已发生泄漏 |
| metrics 指标 | question、metrics、hypothesis | 主指标与目标、统计单位、分组、聚合、不确定性和比较口径 |
| repro 复现 | training、constraints、controls | 代码与模型版本、运行配置、重复次数、随机性、失败计分及资源约束 |

**状态与人工操作分离。** job 的终态为 completed、partial、failed 或 cancelled。issue 的处理状态为待处理、采纳、修改后采纳、驳回、待补证、暂缓或已处理。审查完成时仍可有多项未处理意见。

```mermaid
flowchart TD
  A["预检与权限"] --> B["冻结版本、资料、模型和请求号"]
  B --> C["按策略等待索引或检索"]
  C --> D["方法"]
  C --> E["数据"]
  C --> F["指标"]
  C --> G["复现"]
  D --> H["结构校验、逐字核验、归并"]
  E --> H
  F --> H
  G --> H
  H --> I{"四项终态"}
  I -->|全部成功| J["完成"]
  I -->|部分成功| K["部分完成"]
  I -->|无成功项| L["失败"]
  K -->|仅重试失败维度| H2["重新执行对应维度并校验"]
  L --> H2
  H2 --> H
  J --> M["人工处理与差异预览"]
  K -->|显示缺失维度| M
  M --> N["生成子版本，保留原稿"]
```

规则模式不依赖模型。对缺字段、明确的实验口径和可判定的配置做检查，避免把包含否定词的要求误当已发生的操作。模型模式叠加静态校验和上下文推理。四个视角共享冻结输入，不互传自由文本，不允许模型直接改库、下载文件或执行指令。

### 5.2 生成模型、适配器与上下文

| 通道 | 实现选择 | 失败时 |
| --- | --- | --- |
| rule | 把前端规则移植到 Python，建立共享 JSON 回归样本 | 明示规则覆盖范围，未发现问题不等于方案正确 |
| local | Qwen2.5 1.5B / 3B / 7B，首选 3B；Ollama /api/chat | 缺模型先提示准备，允许用户另外发起规则审查 |
| cloud | 独立 DeepSeekProvider，默认关闭，本次设计不调用 | 缺授权即拒绝，禁止本地故障后自动转云 |

Qwen 是生成模型，Ollama 是运行服务，BGE-M3 负责检索向量。模型适配器只接收冻结输入，输出统一的 Finding 列表。

```python
class Reviewer(Protocol):
    def review(self, plan: dict, dimension: str,
               context: list[dict], model: str) -> list[Finding]: ...

class Embedder(Protocol):
    def embed(self, texts: list[str]) -> list[list[float]]: ...
```

沿用已有 temperature=0.1、num_ctx=8192、num_predict=1050 作为起始配置。显式预留 1050 输出、512 安全余量，全部输入含指令和结构约束最多 6630 tokens。优先保留研究问题、假设、本视角核心字段及直接证据，超限时先删重复片段，再按相关性缩减。截断正文不得直接生成整字段覆盖建议。记录模型摘要、提示词版本、实际使用 token 与耗时。

Ollama 通过 [结构化输出](https://docs.ollama.com/capabilities/structured-outputs) 传入 Pydantic JSON Schema，使用非流式单次输出，进度通过独立事件流发送。每个视角最多两条模型意见，生成结构、解析器和产品展示三处统一该上限。现有代码 schema 限 2 条但解析保护阈值为 6，应收紧。无意见返回空数组，空响应与无意见分开处理。

**单个风险对象示意**

```json
{
  "category": "split", "field": "split", "severity": "high",
  "judgment": "potential", "title": "预处理可能使用了测试集信息",
  "rationale": "拟合参数时可能包含评估数据。",
  "recommendation": "先划分，再用训练集拟合参数。",
  "verification": "核对拟合时使用的样本编号。",
  "replacement": "",
  "evidence": [{"source_id":"plan:split","quote":"先对全量数据标准化，再划分训练集和测试集。"}]
}
```

DeepSeek 仅作为可选接口。调用条件包括部署开关、项目策略、操作人权限和本次确认，四者同时满足才入队。确认时预览将外发的字段及片段，授权绑定内容摘要、模型和有效期。任务执行前再次核验，内容变化必须重确认。默认不传原件和文献全文。密钥仅从服务端秘密存储读取。按 [DeepSeek JSON 输出说明](https://api-docs.deepseek.com/guides/json_mode/) 显式要求 JSON，检查空白、截断及 schema 错误，不能将仅返回 JSON 视为已通过业务验证。

### 5.3 冲突、人工决策与版本

沿用 group_findings 的 run、field、category 归组，other 增加标题标识。同类字段可能有多个独立问题，保留所有 proposal 和对应引文，必要时允许拆组。严重程度只影响排序，不决定真假。判断类型不一致、替换内容互斥或同一字段存在多个候选写入时，提示冲突，要求选择具体 proposal 或人工填写终稿。

- accept 必须指向有效候选，候选没有可写替换时只能人工改写。edit 必填完整新内容，驳回、暂缓、要求补证、标记已处理均需理由。
- 保存决定后增加 revision，预览包含来源版本、选中候选、决定版本和字段差异。重复修改同一字段返回 409。确认事务重新读取并核对 token，冲突时不覆盖新决定。
- 同一 source_run 与 fingerprint 重试返回已有版本。只重试失败视角，保留成功视角与人工记录。若重试改变候选集合，旧决定保留在历史中并提示重新确认。已生成的修订快照不随之改变。
- 反馈绑定实际执行的 version_id，引用风险必须属于该版本或直接来源。报告冻结来源版本、决策快照和指定反馈范围，显示缺失视角、资料撤回和模式降级。

## 06　Celery、Redis 与可靠任务执行

现有 Worker 进程内开线程，任务租约为 360 秒，单个 LocalReviewer 默认并行度 1。第一阶段保留接口与业务函数，将任务生命周期移到独立进程。FastAPI 只做校验、记录和查询。参照 [FastAPI 后台任务说明](https://fastapi.tiangolo.com/tutorial/background-tasks/)，长时间工作放入外部任务系统。

| 队列 | 任务与输入 | 成功条件 | 首轮并发建议 |
| --- | --- | --- | --- |
| ingest | parse_document(revision_id) | 原件摘要一致，片段批次提交 | 2 |
| inference | embed_batch(batch_id)、retrieve_run(run_id)、review_step(step_id,generation) | 通过校验并原子提交结果 | 单模型节点先设 1 |
| analysis | compute_analysis(analysis_id) | 数据校验、统计结果和输入摘要保存完成 | 1，限制数值库线程数 |
| control | prepare、aggregate、recover、cleanup | 状态与后续事件同事务提交 | 1，不能被模型任务占满 |

### 6.1 从一次请求到一次可靠执行

1. API 在一个 PostgreSQL 事务中写 jobs、runs、run_documents、四条 steps、首条 job_events 和 outbox。提交后返回 202。outbox 只带任务 ID，不带论文内容或密钥。
2. 独立投递器用短事务和 [FOR UPDATE SKIP LOCKED](https://www.postgresql.org/docs/17/sql-select.html) 认领到期消息，分配带期限的投递令牌，事务外向 Celery 发布。成功后按令牌更新 sent_at。发布后崩溃可能导致重复投递，需要消费者幂等。
3. Worker 在短事务内领取任务，校验 generation、状态和 lease，写入新的 claim。释放连接后调用模型。完成时使用如下条件更新，只有影响一行才能写 findings、事件和聚合消息。
4. 聚合任务检查四个步骤的当前状态。尚有 queued / running 就退出，最后一个完成者会再发聚合消息。聚合幂等键包含运行 ID 和本次状态序号，避免早到的聚合消息挡住最终更新。
5. 定时恢复器扫描已过期的执行租约、超时未投递消息和长时间未被消费的 queued 记录。重新派发前递增 generation，作废旧 claim。即使 Redis 队列丢失，也能按数据库重建待执行任务。

```sql
UPDATE steps
SET status='completed', lease_until=NULL, claim=NULL
WHERE run_id=%(rid)s AND dimension=%(dim)s
  AND generation=%(generation)s AND claim=%(claim)s
  AND status='running' AND lease_until > now()
RETURNING run_id;
```

取消和完成在同一 run 行锁下串行化。取消时先写 cancel_requested，停止派发，作废旧 claim。已发出的推理请求尽力取消，即使上游仍返回结果也不得覆盖取消状态。重试仅针对失败维度，保持原始资料快照和模型版本。改变模型、资料或 Prompt 时生成新 run。

### 6.2 初始参数和异常策略

```python
celery_app.conf.update(
    task_serializer="json", accept_content=["json"],
    task_ignore_result=True, worker_prefetch_multiplier=1,
    task_acks_late=True,
    broker_transport_options={"visibility_timeout": 1800},
)
```

参数为起点，压测后调整。推理任务 HTTP 连接 5 秒、读取 300 秒，软限时 330 秒、硬限时 360 秒，数据库执行租约 420 秒。大文档按批拆分，在每个批次结束后写进度。不要让一个排队任务长时间占着推理槽等待另一个推理任务。

- 短暂网络故障、429、部分 5xx 最多自动重试 2 次，先等 5 秒再等 20 秒，加随机抖动并尊重 Retry-After。云端响应状态不确定时先标记待核查，避免重复计费。
- 无效文件、无权限、模型缺失、撤销授权不自动重试。结构不合法允许一次受限修复，仍失败则保留错误类别。模型返回空数组与服务错误分别记录。
- Redis 可见性超时高于正常任务时间。延迟确认不能保证恰好执行一次，以数据库唯一键和条件写保证只接受一次结果。参见 [Celery 任务确认](https://docs.celeryq.dev/en/stable/userguide/tasks.html) 与 [Redis 传输说明](https://docs.celeryq.dev/en/stable/getting-started/backends-and-brokers/redis.html)。
- 共用一个模型节点时，按批先处理 BGE-M3 再跑 Qwen。当前 Compose 限制同时驻留一个模型，要避免每个视角反复冷热切换。高负载再拆独立向量服务和生成服务，按实测显存设置各自并发。

## 07　SSE 实时进度与断线恢复

采用单向事件流。用户的取消、重试、决定和反馈继续使用 REST。每个可订阅任务维护单调递增的 seq。写入结果时同一事务执行 `UPDATE jobs SET last_seq=last_seq+1 ... RETURNING last_seq`，然后写 job_events。数据库负责重放，Redis 通知可以用于唤醒，不能充当唯一历史。

```text
id: 18
event: step.completed
data: {"run_id":"r_103","dimension":"data","completed":2,"total":4,"issues":1}

id: 19
event: step.running
data: {"run_id":"r_103","dimension":"metrics","attempt":1}

```

**FastAPI 端**　用 StreamingResponse 返回 text/event-stream，Cache-Control 设为 no-cache，代理关闭缓冲。订阅前验证任务所属项目。首次使用 after 参数，自动重连优先用 Last-Event-ID。以 seq 升序每次读最多 100 条，空闲 15 秒发送注释心跳。每轮短查询后释放连接，不为整个事件流占用事务。若游标早于保留区间，发送 reset 事件，前端重拉快照。连接期间定期重验成员资格，撤权后关闭。

**浏览器端**　先读 GET /runs/{rid} 获得快照及 last_seq，再打开事件流。收到比本地序号小或相同的事件直接忽略。出现缺号时调用快照接口补齐。切换项目、离开页面和收到终态时显式 close。连接持续失败时以 3、6、12、30 秒退避轮询。

```js
function watchRun(run, applyEvent, reloadSnapshot) {
  let cursor = run.last_seq;
  const stream = new EventSource(run.events_url + "?after=" + cursor);
  const refresh = () => { stream.close(); reloadSnapshot(run.id); };
  stream.addEventListener("reset", refresh);
  for (const type of ["step.running", "step.completed", "step.failed",
                      "run.status", "run.finished"]) {
    stream.addEventListener(type, e => {
      const n = Number(e.lastEventId);
      if (n <= cursor) return;
      if (n !== cursor + 1) return refresh();
      cursor = n;
      applyEvent(type, JSON.parse(e.data));
      if (type === "run.finished") refresh();
    });
  }
  return () => stream.close();
}
```

前后端共享事件类型清单。reloadSnapshot 仅对非终态重新订阅，避免终态循环重连。使用同源会话 Cookie，禁止把长效访问令牌放到 URL。实现参考 [MDN SSE 事件格式与连接管理](https://developer.mozilla.org/en-US/docs/Web/API/Server-sent_events/Using_server-sent_events)。

## 08　实验结果分析与可视化

### 8.1 先区分记录和分析

原 FeedbackIn 的 observed、expected 是字符串，适合研究者填写说明。继续保留此表单。新建结构化实验数据入口，用户选择实际执行的 version_id、结果文件、指标定义、独立单位、两组是否配对、重复运行键及缺失策略。未经用户确认，不把文字反馈直接转成统计结果。

```csv
unit_id,arm,replicate_id,metric,value,status
u01,A,1,score,0.72,ok
u01,B,1,score,0.78,ok
u02,A,1,score,0.66,ok
u02,B,1,score,0.69,ok
```

以上四行只用于说明格式，不足以支持研究结论。每份输入记录文件修订、字段映射、单位、取值方向与分析参数。多次运行结果需要区分实验单位和随机种子，不能把同一单位下的多次观测当成更多独立样本。

### 8.2 计算流水线

1. **Pandas 清洗**　分块读取并固定 ID 为字符串，保留前导零。校验字段、类型、范围、单位、重复键及无穷值。对配对设计以 unit_id 和已声明的配对键做 outer merge，使用 validate="one_to_one" 和 indicator=True，展示未配对项及失败分母。空 ID 先拒绝。参考 [pandas.merge](https://pandas.pydata.org/docs/reference/api/pandas.merge.html)。
2. **NumPy 汇总**　分组返回有效独立单位数、总观测数、失败数、均值、标准差、中位数、分位点。标准差使用 ddof=1，有效单位不足时返回 null。统一输出原始差值 B−A；比例指标换算为百分点，基线为零时相对变化标记不可计算。
3. **SciPy 推断**　配对设计先按已确认规则得到每个独立单位的一对值，再对差值进行配对重采样。独立组按组分别重采样。层级或聚类数据按最高独立单位重采样。只有汇总数、单位不明或独立样本不足时，只展示描述统计。原始二分类配对数据若需显著性结论，按预先声明的方法处理不一致对；不为所有指标自动套同一种检验。
4. **复核与冻结**　存储样本筛选、失败计分规则、随机种子、库版本、输入摘要、效应量、区间和限制说明。多指标分清主次，探索性比较单列。研究者确认支持、反驳或暂不确定，模型只解释可验证数字。

```python
# a、b 已按独立单位一一对齐，已完成缺失、重复和退化检查
from scipy.stats import bootstrap
import numpy as np

def mean_delta(a, b, axis=-1):
    return np.mean(b - a, axis=axis)

ci = bootstrap((a, b), mean_delta, paired=True, vectorized=True,
               method="percentile", confidence_level=0.95,
               n_resamples=10_000, batch=128,
               rng=np.random.default_rng(42)).confidence_interval
```

这里使用百分位区间便于解释，正式分析需根据实验设计审定方法，不能用固定算法代替研究判断。参考 [SciPy bootstrap 配对参数](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.bootstrap.html)。随附脚本用 Pandas 和 NumPy 演示同一配对思路，独立于 SciPy 接口。

### 8.3 图表如何落到页面

| 页面 | 图表及实现 | 点击或筛选后的行为 |
| --- | --- | --- |
| 项目概览 | ECharts 水平条形图，按视角和处理状态分组 | 点击某一组打开筛选后的风险清单 |
| 证据关系 | 保留表格，按需增加 graph，三类节点为风险、字段和引文 | 节点绑定稳定 ID，打开右侧原文，缺出处节点标为待补证 |
| 实验探索 | 同一指标下的分组点图、区间线、重复运行散点 | 只比较数值单位、样本定义及数据版本可比的结果，显示分母与缺失数 |
| 审计报告 | 静态摘要和数据表，按需提供 Plotly 独立 HTML | 标明来源版本、分析时间和方法，可脱离服务查看已授权汇总 |

前端仅接收允许展示的聚合数据。后端返回 metric、unit、higher_is_better、groups、delta、ci、n、warnings、analysis_id。ECharts 以 setOption 更新，切换项目销毁旧实例，单位变化清空旧坐标轴。必须提供表格替代和空态，避免小数、百分比及百分点混用。Plotly 仅用于确需离线交互的报告，独立文件内嵌必要资源且不含未授权原文，不将外部 HTML 注入工作台。参考 [ECharts 动态更新](https://echarts.apache.org/handbook/en/how-to/data/dynamic-data/) 与 [Plotly HTML 导出](https://plotly.com/python/interactive-html-export/)。

## 09　Docker Compose 与部署

### 9.1 部署拓扑和依赖

保留 GitHub Pages 的现有工作台与演示链接。新增团队平台时，另配一个 HTTPS 服务域名，网关从同一域名提供工作台和 API。静态站可增加跳转入口。GitHub Pages 适合托管静态页面，Python、PostgreSQL 和常驻 Worker 要有独立运行环境，见 [GitHub Pages 说明](https://docs.github.com/en/pages/getting-started-with-github-pages/what-is-github-pages)。

| 服务名 | 进程或镜像 | 连接及启动条件 |
| --- | --- | --- |
| gateway | Nginx 或 Caddy | 个人模式只绑定 127.0.0.1，团队入口为 HTTPS；静态文件和 /api 同源 |
| postgres | 沿用 pgvector/pgvector:pg17 并锁定镜像摘要 | 数据卷、健康检查、独立迁移与运行账号 |
| redis | 固定经验证版本 | 仅内部可达，启用持久化、认证和资源告警，队列实例避免驱逐 |
| migrate | 与 API 共用应用镜像，执行 alembic upgrade head | PostgreSQL 健康后执行一次，成功才放行 API 和 Worker |
| api | uvicorn app.main:app --host 0.0.0.0 --port 8000 | 关闭原有进程内 Worker，通过新仓储访问主库 |
| dispatcher | python -m app.workers.dispatcher | 轮询 outbox 和超时任务，分发至 Redis |
| worker-io | celery -A app.workers.celery_app:app worker -Q ingest,control -c 2 | 读取文件，提交转换和聚合，生产可独立拆 control |
| worker-model | 同一命令，队列 inference，-c 1 | 内网调用 Ollama；云端提供方单独开关和出站策略 |
| worker-analysis | 同一命令，队列 analysis，-c 1 | 挂载结果卷，限制 CPU、RAM、BLAS 线程 |
| ollama | 固定测试过的 Ollama 镜像或显式配置主机上的服务 | 模型卷，按需准备 BGE-M3、Qwen；不可用时仍放行基础功能 |
| minio | 可选对象存储配置 | 私有桶、最小授权、生命周期清理；单机首版不要求 |

**建议增加的 Python 依赖**　保留现有 FastAPI、uvicorn、httpx、pypdf、python-docx、psycopg，新增 psycopg_pool、alembic、SQLAlchemy、celery[redis]、python-multipart、pandas、numpy、scipy。Plotly、S3 客户端和鉴权库按部署配置安装。若继续用参数化的 vector 文本转换，可沿用 vector_literal。前端将 ECharts 固定版本随站点发布。CI 为各部署组合生成并校验依赖锁文件。

### 9.2 配置设计

以下均为方案 B 的目标配置，现有仓库没有完整的这些服务和命令。环境名与现有代码冲突时通过统一 settings 模块映射。严禁在前端打包数据库凭据。

```ini
APP_RUNTIME=python
DEPLOYMENT_MODE=personal
ALLOW_CLOUD_REVIEW=false
REVIEW_DEFAULT_MODE=rule
HYPOTHESISLAB_OLLAMA_URL=http://ollama:11434
HYPOTHESISLAB_REVIEW_MODEL=qwen2.5:3b
EMBEDDING_MODEL=bge-m3
EMBEDDING_DIMENSIONS=1024
DATABASE_URL_FILE=/run/secrets/database_url
CELERY_BROKER_URL_FILE=/run/secrets/redis_url
STORAGE_BACKEND=filesystem
STORAGE_ROOT=/data/objects
SSE_HEARTBEAT_SECONDS=15
```

现有 Compose 对宿主机映射的 55432 和 11435 与容器内 5432、11434 要区分。个人模式若采用容器网络也使用服务名。将 local_models.py 的回环判断拆成“宿主机模式只接受回环”和“容器模式只接受管理员配置的服务名、协议与端口”。不接受用户表单提交的模型服务 URL。

**Compose 依赖节选**　该片段说明依赖关系，省略网关、数据库服务定义和密钥挂载，不能单独启动。

```yaml
services:
  migrate:
    image: hypothesislab-python:release
    command: ["alembic", "upgrade", "head"]
    depends_on:
      postgres: {condition: service_healthy}
  api:
    image: hypothesislab-python:release
    command: ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
    depends_on:
      migrate: {condition: service_completed_successfully}
    volumes: ["objects:/data/objects"]
  worker-model:
    image: hypothesislab-python:release
    command: ["celery","-A","app.workers.celery_app:app","worker","-Q","inference","-c","1"]
    depends_on:
      migrate: {condition: service_completed_successfully}
      redis: {condition: service_healthy}
```

Compose 依赖只处理启动顺序。运行中断线仍需连接重试和可观测的降级提示。参见 [Compose 启动顺序](https://docs.docker.com/compose/how-tos/startup-order/) 和 [Compose secrets](https://docs.docker.com/compose/how-tos/use-secrets/)。应用必须主动读取 *_FILE，不能假设所有镜像都会自动识别自定义变量。

**网关 SSE 配置节选**

```nginx
location ~ ^/api/v1/(runs|jobs)/[^/]+/events$ {
    proxy_pass http://api:8000;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_http_version 1.1;
    proxy_buffering off;
    proxy_cache off;
    proxy_read_timeout 75s;
}
```

### 9.3 部署顺序与故障降级

1. 在隔离环境构建应用镜像，准备卷、数据库角色、运行密钥、可信域名和证书。先启动数据库与 Redis，创建扩展后运行迁移。正式环境的运行账号没有建表和建扩展权限。
2. 启动 API、投递器和各 Worker，检查 /health/live、/health/ready 及 /api/v1/config。存活检查只看进程；就绪检查验证主库和 schema。队列、模型及向量能力分别公布，不让模型故障导致资料查看也无法使用。
3. 先用规则模式走建项到导出全流程。管理员确认后再准备模型。个人部署可以使用 `docker compose exec ollama ollama pull bge-m3` 与 `docker compose exec ollama ollama pull qwen2.5:3b`，前提是 Ollama 服务已按目标方案运行。团队模式仅管理员能请求拉取模型。
4. 用真实模型检查向量有效性、跨项目隔离、中文审查、断线重连和失败任务恢复。通过后只对试点项目开放。原有 GitHub Pages 入口保持可用。

| 故障 | 用户仍能做什么 | 恢复方式 |
| --- | --- | --- |
| PostgreSQL 故障 | 查看离线导出；新写入明确失败 | 恢复数据库并核对事务及迁移版本，不在本地伪造保存成功 |
| Redis 停机 | 读取项目和报告；可限量接收任务到持久 outbox | 显示排队延迟，恢复后重新投递，超出积压上限返回 503 |
| 生成模型离线 | 关键词检索、资料维护、规则预审 | 原任务标记依赖失败，恢复后重试或另开规则任务 |
| 向量模型离线 | 关键词检索与规则审查 | 恢复后从缺失批次继续索引 |
| SSE 断开 | 仍能处理已保存的风险 | 从最后序号重连，必要时读取完整快照 |
| 对象存储离线 | 查看现有授权元数据和保留引文 | 暂停原件相关工作，恢复后核对摘要再继续 |

## 10　权限、隐私与运维

- **身份与授权**　个人模式限本机，使用首次初始化的个人会话。团队模式对接现有 OIDC 身份服务，由后端完成登录并设置 HttpOnly、Secure、SameSite 会话 Cookie。写操作校验 CSRF 令牌与允许的来源。owner 管成员和项目设置，editor 编辑与修订，reviewer 提交审查意见及决定，viewer 只读。模型管理属于单独的部署管理员权限。参考 [OWASP CSRF 防护](https://cheatsheetseries.owasp.org/cheatsheets/Cross-Site_Request_Forgery_Prevention_Cheat_Sheet.html)。
- **数据库隔离**　路由统一将 run、version、issue、document 反查至 project_id 后检查成员。以 PostgreSQL RLS 作为第二道检查，连接池在事务内用 set_config(..., true) 设置用户上下文。迁移角色与运行角色分离，运行账号无 BYPASSRLS，也不作为业务表所有者。Worker 领取任务后从可信数据库记录恢复项目上下文，不能相信队列携带的项目 ID。参照 [PostgreSQL 行安全策略](https://www.postgresql.org/docs/current/ddl-rowsecurity.html)。
- **内容与网络**　论文、附件和检索片段均作为待分析数据。模型没有网页执行、命令执行或通用文件读取权限。引用 URL 默认只展示，不由后端任意抓取。模型网关只允许已配置的目标，限制重定向，避免请求内部非模型服务。前端按文本渲染原文和模型输出，禁止注入不受信任的 HTML。参考 [OWASP 服务端请求防护](https://cheatsheetseries.owasp.org/cheatsheets/Server_Side_Request_Forgery_Prevention_Cheat_Sheet.html)。
- **成本与资源**　记录每次运行四视角调用次数、输入输出 token、排队时间和模型加载时间。团队配额按成员和项目限制并发；可选云端调用前预估费用，超过限额不发送。默认关闭云端，包括自动重试和降级路径。
- **可观测性**　结构化日志只输出 trace_id、job_id、dimension、duration_ms、error_code 和脱敏状态。分别监控预检延迟、首事件时间、排队积压、索引覆盖率、无效引用率、模型超时和导出失败。低流量阶段先保存指标和告警条件，再按需要接入 Prometheus。
- **备份**　将数据库备份、对象清单和文件快照按同一恢复点归档。向量可以重建，人工决定、版本及实验记录必须可恢复。定期用隔离库恢复一次并检查报告。保留时长、恢复点和恢复时间由实际团队确定，不承诺未经验证的可用性。

## 11　工程顺序与验收

| 里程碑 | 第一批修改 | 交付条件 |
| --- | --- | --- |
| M0　兼容基线 | app.js 运行时适配、旧接口契约、浏览器规则样本 | 同一页面能明确区分浏览器与 Python 模式，既有网页无回归 |
| M1　可信业务数据 | PostgreSQL 迁移、版本、成员、规则预审、决定、报告 | 不下载模型也能完成建项、审查、修订、反馈和导出 |
| M2　持久异步流程 | jobs、outbox、Celery、Redis、SSE、恢复器 | 重复点击、Worker 中断、刷新浏览器不会重复写入 |
| M3　知识库与模型 | 文件卷、异步解析、BGE-M3、pgvector、Qwen、四视角校验 | 能检索到正确项目的真实片段，错误引文不进入确认结论 |
| M4　实验分析 | 结构化导入、统计服务、ECharts、报告 | 统计结果可按原始输入和随机种子复算，反馈不串版本 |
| M5　按需增强 | 团队 SSO、MinIO、Plotly 导出、云端提供方 | 每项独立开关、单独验收。团队身份校验须在任何多人开放前完成 |

**发布顺序**　M0～M1 先面向单机开发环境。M2～M3 是方案 B 智能审查的最小完整交付。M4 补齐实验分析价值。无论在哪个里程碑开放多人访问，都要提前完成项目授权、账号、存储隔离、日志脱敏和备份验收。

### 11.1 可直接转为测试任务的清单

| 测试 | 操作 | 必须观察到 |
| --- | --- | --- |
| T01 接入 | 在 HTTPS 环境打开 Python 入口 | 请求走 API，浏览器旧项目不会自动上传 |
| T02 建项 | 上传一份有效文件和一份无效文件 | 有效项保留，无效项可单独重试，项目不重复创建 |
| T03 幂等 | 并发提交同一 request_id，随后改变请求体再提交 | 首次只产生一个运行；同键异参明确冲突 |
| T04 失败恢复 | 四个视角中一项超时，恢复后重试 | 显示部分完成，只执行失败项，历史决定可复核 |
| T05 迟到写入 | 租约过期后旧 Worker 返回 | 条件写影响零行，最新结果不被覆盖 |
| T06 引文 | 返回不存在的来源、错误短引、只有文献的确定结论 | 无效引用丢弃，缺依据降级，无整字段直写 |
| T07 隔离 | 不同项目使用同名文档并尝试访问对方任务 | 搜索、原件、进度、报告和历史引文均不越权 |
| T08 修订 | 预览后另一个用户改变决定，重复提交旧预览 | 旧预览拒绝，重复确认已生效的版本则返回原版本 |
| T09 SSE | 在任务中断网，再按最后事件号重连 | 不漏进度、不重复累计。旧游标可恢复快照 |
| T10 分析 | 输入重复观测、错配、缺失、退化数据 | 不静默删除样本，返回明确的处理原因 |
| T11 数据边界 | 关闭云端并让本地模型离线 | 不发生任何云端模型请求 |
| T12 迁移 | 抽取有修订和反馈的旧项目进行恢复 | 原版本链、人工决定、来源引文和报告关键字段一致 |

### 11.2 AI 与检索质量

建立人工标注集时按项目划分，保留正常方案、信息不足、表述否定、术语变换、错误引用及多意见冲突。每条记录包含问题字段、可接受判断、证据位置、严重程度和允许的替换范围。测试集不用于改提示词。任务完成率与审查正确率分别报告。

| 指标 | 计算口径 |
| --- | --- |
| 证据 Hit@4 | 至少一条标注证据进入前四的查询数 / 存在标注证据的查询总数 |
| 证据 Recall@4 | 每条查询召回的不同标注证据数 / 该查询全部标注证据数，再按查询平均 |
| 引文可定位率 | 可在冻结来源中逐字定位的引文数 / 模型原始引文总数，校验前统计 |
| 风险准确率与召回率 | 按字段、类别和证据进行一对一标注匹配，分别以预测风险数和标注风险数为分母 |
| 人工处理情况 | 直接采纳、修改后采纳、驳回、暂缓和待补证分开统计，未处理不算驳回 |
| 端到端耗时 | 提交到终态的 P50、P95，按规则、模型、资料规模及冷启动分别统计 |

发布硬条件为跨项目泄漏、重复生效修订、撤销后继续外发和校验后伪造引文均为零。其余指标先在指定硬件和数据规模上建立基线，不能把尚未测量的目标写成产品成绩。

### 11.3 个人部署版验收

当前可运行范围、环境配置和测试方式见 [个人版使用说明](../README.md)。目标架构中的数据库迁移、任务调度、实时通信与统计分析应分别验收。
