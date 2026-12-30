import asyncio
import hashlib
import os
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import Lock

from fastapi import BackgroundTasks, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from .deepseek import BUPT_PREFIX, ProviderError, api_key, check_connection, is_cloud, selected_model
from .rules import RULE_MODEL
from . import experiments
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .domain import (DIMENSIONS, FIELDS, REQUIRED, EvidenceRating, RATING_LABELS, DecisionIn, DocumentIn, FeedbackIn,
                     PlanIn, ProjectIn, ReviewIn, RetryIn, RevisionIn, SearchIn, preflight)
from .retrieval import keyword_ranks, MAX_UPLOAD, chunk_text, parse_document
from .knowledge import import_references
from .local_models import REVIEW_MODELS, download_progress, installed_models, model_tag
from .review import LocalReviewer, Worker, add_run, existing_run, run_view
from .vector_rag import RagUnavailable, VectorRAG, review_query
from .store import configured_store, add_document, add_project, add_version, decode, encode, get_version, key, utc


def require(value, message="记录不存在"):
    if value is None:
        raise HTTPException(404, message)
    return value


def project_row(db, pid):
    return require(db.execute("SELECT * FROM projects WHERE id=?", (pid,)).fetchone(), "项目不存在")


def run_issue(run, iid):
    return require(next((r for r in run["issues"] if r["id"] == iid), None), "风险不存在")


def diff(parent, other):
    return [{"field": field, "before": parent[field], "after": other[field]}
            for field in FIELDS if parent[field] != other[field]]


def revision_preview(run, selected):
    fields = run["version"]["content"].copy()
    changes = []
    occupied = set()
    for issue in run["issues"]:
        decision = issue["decision"]
        if issue["id"] not in selected or not decision or decision["action"] not in {"accept", "edit"}:
            continue
        field = issue["field"]
        if field in occupied:
            raise HTTPException(409, f"「{FIELDS[field]}」有多条候选替换，请选择一条")
        occupied.add(field)
        replacement = decision["replacement"]
        if fields[field] == replacement:
            continue
        changes.append({"issue_id": issue["id"], "field": field, "title": issue["title"],
                        "before": fields[field], "after": replacement, "decision": decision["action"],
                        "proposal_id": decision["proposal_id"], "updated": decision["updated"]})
        fields[field] = replacement
    if not changes or len(changes) != len(set(selected)):
        raise HTTPException(409, "仅能提交已采纳且会改变字段的建议")
    token = hashlib.sha256(encode({"run_id": run["id"], "changes": changes}).encode()).hexdigest()
    return {"token": token, "content": fields, "changes": changes, "parent_id": run["version_id"]}


def make_report(run, versions, feedback):
    label = {"accept": "已采纳", "edit": "修改后采纳", "reject": "已驳回", "evidence": "待补证",
             "defer": "已暂缓", "resolve": "已处理", "reset": "待处理"}
    levels = {"critical": "严重", "high": "高", "medium": "中", "low": "低"}
    judgments = {"confirmed": "方案缺陷", "potential": "潜在风险", "insufficient": "信息不足"}
    status = {"queued": "排队中", "running": "审查中", "completed": "已完成", "partial": "部分完成", "failed": "失败"}
    source = run["version"]
    local_time = datetime.fromisoformat(run["created"]).astimezone(timezone(timedelta(hours=8)))
    lines = ["# HypothesisLab 实验前审计报告", "",
             f"- 方案版本 v{source['number']}", f"- 模型 {run['model']}",
             f"- 审查状态 {status[run['status']]}", f"- 运行时间 {local_time:%Y-%m-%d %H:%M:%S}（UTC+8）", "",
             "## 视角完成情况", ""]
    if is_cloud(run["model"]):
        lines.insert(4, "- 云端审查范围 " + ("方案及检索片段" if run["has_excerpts"] else "仅当前方案字段"))
    if run.get("usage"):
        u = run["usage"]
        price = u["estimated_cny"]
        cost = ("北邮网关费用请以校方记录为准。" if run["model"].startswith(BUPT_PREFIX) else
                f"已计量 API 费用估算 ¥{price[0]:.8f}–{price[1]:.8f}。")
        lines.insert(4, f"- 已计量 {u['metered_calls']} 次，缺少计量 {u['unmetered_calls']} 次，"
                     f"输入 / 输出 {u['input_tokens']} / {u['output_tokens']} tokens，"
                     f"累计任务用时 {u['work_ms']} ms。{cost}"
                     "不含未返回用量的调用与本地硬件成本。")
    if run.get("trace"):
        lines.insert(4, "- 审查策略 " + {"mcp":"MCP 本地取证","tools":"本地工具取证","probe":"四项定向核查","direct":"直接审查"}[run["strategy"]]
                     + " · 工具执行次数 " + str(sum(e["event"]=="tool" for e in run["trace"])))
    for step in run["steps"]:
        error = f"。{step['error']}" if step["error"] else ""
        lines.append(f"- {DIMENSIONS[step['dimension']][0]} · {status[step['status']]}{error}")
    if run.get("strategy")=="probe":
        lines.append("- 定向核查仅覆盖归因混杂、划分前拟合、择优报告和种子记录，不对其他风险作结论。")
        for e in run["trace"]:
            if e["event"]=="probe":
                lines.append(f"- {DIMENSIONS[e['dimension']][0]} · 第 {e['attempt']} 次 · {e['verdict']}")
    lines += ["", "## 方案快照", ""]
    lines.extend(f"- **{FIELDS[field]}** {source['content'][field] or '待补充'}" for field in FIELDS)
    lines += ["", "## 审查发现", ""]
    if counts := run.get("evidence_reviews"):
        lines.extend([f"引文支撑度人工复核 {counts['reviewed']}/{counts['eligible']} 条有引文的审查意见。"
                      + "，".join(f"{label} {counts[k]}" for k,label in RATING_LABELS.items()) + "。", ""])
    for issue in run["issues"]:
        decision = issue["decision"]
        decision_label = label[decision["action"]] if decision else "待处理"
        lines.extend([f"### {issue['title']}", "", f"- {levels[issue['severity']]} · {judgments[issue['judgment']]} · {decision_label}"])
        if len(issue["proposals"]) > 1:
            lines.append(f"- {len(issue['proposals'])} 条意见 · {issue.get('reason', '')}")
        if decision and decision["note"]:
            lines.append("- 处理说明 " + decision["note"])
        if decision and decision["replacement"]:
            lines.append("- 已采纳的改写 " + decision["replacement"])
        for proposal in issue["proposals"]:
            lines.append(f"- {DIMENSIONS[proposal['dimension']][0]} · {proposal['model']} · {judgments[proposal['judgment']]} · {proposal['rationale']}")
            lines.extend(f"  - {ref['name']} / {ref['locator']}「{ref['quote']}」"
                         + (f" <{ref['url']}>" if ref.get("url") else "") for ref in proposal["evidence"])
            if proposal.get("rating"):
                lines.append("  - 引文人工复核 " + RATING_LABELS[proposal["rating"]])
            if not proposal["evidence"]:
                lines.append("  - 待核实方案原文或补充资料")
            lines.extend([f"  - 建议 {proposal['recommendation']}", f"  - 验证 {proposal['verification']}"])
        lines.append("")
    if not run["issues"]:
        lines.extend(["当前完成的视角没有发现可报告的风险。", ""])
    lines += ["## 修订版本", ""]
    for version in versions:
        lines.append(f"### v{version['number']}（基于 v{source['number']}）")
        for change in version["changes"]:
            lines.extend([f"- {FIELDS[change['field']]} · {change['title']}",
                          f"  - 修改前 {change['before']}", f"  - 修改后 {change['after']}"])
        lines.append("")
    if not versions:
        lines.extend(["未生成修订版本。", ""])
    lines += ["## 实验结果反馈", ""]
    for item in feedback:
        value = item["data"]
        outcome = {"supports": "支持", "contradicts": "反驳", "inconclusive": "暂不确定"}[value["outcome"]]
        lines.extend([f"- v{item['number']} · {value['metric']} · 观察值 {value['observed']} · {outcome}",
                      f"  - 预期 {value['expected'] or '未填写'}",
                      f"  - 记录 {value['note']}"])
        if value.get("experiment_id"):
            lines.append("  - 关联实验 "+value["experiment_id"][:8])
        if value["issue_id"]:
            lines.append("  - 关联风险 " + value["issue_id"])
    return "\n".join(lines) + "\n"


def create_app(db_path=None, provider=None, rag=None):
    store = configured_store(db_path)
    provider = provider or LocalReviewer()
    rag = rag or VectorRAG()
    downloads = Lock()
    external_queue = db_path is None and bool(os.getenv("HYPOTHESISLAB_BROKER"))
    if external_queue and store.backend != "postgres":
        raise RuntimeError("独立任务进程需要 HYPOTHESISLAB_DATABASE_DSN")

    def model_choices():
        return {"embedding": rag.model, "review": provider.model}

    def model_ready(model=None):
        if is_cloud(model):
            return isinstance(provider, LocalReviewer) and bool(api_key())
        if model == RULE_MODEL:
            return True
        if isinstance(provider, LocalReviewer):
            return provider.supports(model or provider.model) and provider.ready(model)
        return provider.ready() if hasattr(provider, "ready") else provider.configured

    def retrieve(db, project_id):
        return [dict(row) for row in db.execute("""
            SELECT c.*,d.name,d.url FROM chunks c JOIN documents d ON d.id=c.document_id
            WHERE d.project_id=?
        """, (project_id,))]


    @asynccontextmanager
    async def lifespan(app):
        store.initialize()
        if external_queue:
            from .jobs import Dispatcher
            worker = Dispatcher(store)
        else:
            worker = Worker(store, provider)
        app.state.worker = worker
        worker.thread.start()
        try:
            yield
        finally:
            worker.stop.set()
            worker.wakeup.set()
            worker.thread.join(timeout=3)
            store.close()

    app = FastAPI(title="HypothesisLab", lifespan=lifespan)
    app.include_router(experiments.routes(store))
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "testserver"])
    static = Path(__file__).with_name("static")
    app.mount("/assets", StaticFiles(directory=static), name="assets")

    @app.exception_handler(RagUnavailable)
    async def rag_error(request, exc):
        return JSONResponse({"detail": str(exc)}, status_code=503)

    @app.middleware("http")
    async def local_requests(request, call_next):
        origin = request.headers.get("origin")
        if origin and origin != str(request.base_url).rstrip("/") and request.url.path.startswith("/api/"):
            return JSONResponse({"detail": "仅支持从当前个人工作台访问"}, status_code=403)
        return await call_next(request)

    @app.get("/health")
    def health():
        with store.connect() as db:
            db.execute("SELECT 1").fetchone()
        return {"status":"ok", "storage":store.backend, "queue":"celery" if external_queue else "thread"}

    @app.get("/", include_in_schema=False)
    def home():
        return FileResponse(static / "index.html")

    @app.get("/api/config")
    def config():
        installed = installed_models() if isinstance(provider, LocalReviewer) else None
        local = {role: {"name": name, "ready": model_tag(name) in (installed or set())}
                 for role, name in model_choices().items()}
        ready = local["review"]["ready"] if isinstance(provider, LocalReviewer) else model_ready()
        choices = [{"name": name, "label": label, "size": size, "ready": model_tag(name) in (installed or set())}
                   for name, label, size in REVIEW_MODELS] if isinstance(provider, LocalReviewer) else []
        if all(item["name"] != provider.model for item in choices):
            choices.append(dict(name=provider.model, label="自定义", size="", ready=ready))
        default = provider.model
        if isinstance(provider, LocalReviewer):
            choices.insert(0, dict(name=RULE_MODEL, label="无需模型", size="", ready=True))
            cloud_id = selected_model()
            label = "北邮网关" if cloud_id.startswith(BUPT_PREFIX) else "DeepSeek 官方"
            choices.insert(1, dict(name=cloud_id, label=label, size="", cloud=True,
                                   ready=bool(api_key()) and cloud_id != "bupt/unconfigured"))
            default = RULE_MODEL
            ready = True
        vector_ready = bool(getattr(rag, "dsn", None) and local["embedding"]["ready"])
        return {"runtime":"python", "storage":store.backend, "vector_ready":vector_ready, "fields": FIELDS, "required": REQUIRED, "dimensions": {k: v[0] for k, v in DIMENSIONS.items()},
                "model_ready": ready, "model": default, "embedding_model": rag.model, "upload_limit": MAX_UPLOAD,
                "ollama_ready": installed is not None, "local_models": local, "review_models": choices,
                "workspace_api": 2}

    @app.post("/api/deepseek/check")
    def check_cloud():
        try:
            return check_connection()
        except ProviderError as exc:
            raise HTTPException(503, str(exc)) from None

    def verify_cloud(consent, model):
        if model != selected_model():
            raise HTTPException(409, "服务地址或模型已切换，请刷新页面并重新发起审查")
        if not consent:
            raise HTTPException(422, "请先确认向 DeepSeek 发送本次审查内容")
        if not isinstance(provider, LocalReviewer):
            raise HTTPException(422, "当前工作台未启用云端审查")
        check_cloud()

    @app.post("/api/models/{role}/download")
    def download_model(role: str, model: str | None = None):
        if role not in model_choices():
            raise HTTPException(404, "模型类型不存在")
        name = model_choices()[role]
        if model is not None:
            if role != "review" or not isinstance(provider, LocalReviewer) or not provider.supports(model):
                raise HTTPException(422, "请选择支持的本地审查模型")
            name = model
        if name.endswith((":cloud", "-cloud")):
            raise HTTPException(422, "请选择可在 Ollama 本地运行的模型标签")
        installed = installed_models()
        if installed is None:
            raise HTTPException(503, "请先启动本地 Ollama，再刷新模型状态")
        if model_tag(name) in installed:
            return StreamingResponse(iter(['{"done":true}\n']), media_type="application/x-ndjson")
        def stream():
            if not downloads.acquire(blocking=False):
                yield encode({"error": "已有一个模型正在下载"}) + "\n"
                return
            try:
                for event in download_progress(name):
                    yield encode(event) + "\n"
            finally:
                downloads.release()

        return StreamingResponse(stream(), media_type="application/x-ndjson")

    @app.get("/api/projects")
    def projects():
        with store.connect() as db:
            return [dict(r) for r in db.execute("SELECT * FROM projects ORDER BY rowid")]

    @app.post("/api/projects", status_code=201)
    def create_project(body: ProjectIn):
        with store.connect(write=True) as db:
            return dict(project_row(db, add_project(db, body.title, body.description, body.objective)))

    @app.get("/api/projects/{pid}")
    def project(pid: str):
        with store.connect() as db:
            row = project_row(db, pid)
            versions = [decode(r, "content", "changes") for r in db.execute(
                "SELECT * FROM versions WHERE project_id=? ORDER BY number DESC", (pid,))]
            documents = [dict(r) for r in db.execute("""SELECT d.*,COUNT(c.id) AS chunks FROM documents d
                LEFT JOIN chunks c ON c.document_id=d.id WHERE d.project_id=? GROUP BY d.id ORDER BY d.rowid DESC""", (pid,))]
            return dict(row, versions=versions, documents=documents)

    @app.post("/api/projects/{pid}/versions", status_code=201)
    def create_version(pid: str, body: PlanIn):
        with store.connect(write=True) as db:
            project_row(db, pid)
            data = body.content.model_dump()
            if body.parent_id:
                parent = require(get_version(db, body.parent_id))
                if parent["project_id"] != pid:
                    raise HTTPException(404, "方案不属于此项目")
                changes = diff(parent["content"], data)
                if not changes:
                    return parent
            else:
                changes = []
            return add_version(db, pid, body.parent_id, data, changes)

    @app.get("/api/versions/{vid}/preflight")
    def version_preflight(vid: str):
        with store.connect() as db:
            return preflight(require(get_version(db, vid))["content"])

    @app.get("/api/versions/{vid}/runs")
    def version_runs(vid: str):
        with store.connect() as db:
            require(get_version(db, vid))
            return [dict(row) for row in db.execute("SELECT * FROM runs WHERE version_id=? ORDER BY rowid DESC", (vid,))]

    @app.post("/api/versions/{vid}/runs", status_code=202)
    def start(vid: str, body: ReviewIn, request: Request):
        with store.connect() as db:
            version = require(get_version(db, vid))
            check = preflight(version["content"])
            if not check["ready"]:
                raise HTTPException(422, {"message": "请补齐必填字段", "fields": check["blocked"]})
            if rid := existing_run(db, version, body.request_id):
                return {"id": rid}
            chunks = [] if (body.strategy=="probe" or body.model==RULE_MODEL
                            or (is_cloud(body.model) and not body.include_excerpts)) else retrieve(db, version["project_id"])
        model = body.model or (RULE_MODEL if isinstance(provider, LocalReviewer) else provider.model)
        if body.use_memory and body.strategy not in ("tools", "mcp"):
            raise HTTPException(422, "历史决策仅可用于本地工具取证")
        if body.strategy in ("tools", "mcp", "probe") and (is_cloud(model) or model == RULE_MODEL
                                         or not isinstance(provider, LocalReviewer)):
            raise HTTPException(422, "取证与定向核查只支持本机模型")
        if is_cloud(model):
            verify_cloud(body.cloud_consent, model)
        elif model != RULE_MODEL and (not provider.supports(model) if isinstance(provider, LocalReviewer) else model != provider.model):
            raise HTTPException(422, "请选择支持的本地审查模型")
        if not model_ready(model):
            raise HTTPException(503, f"请先下载审查模型 {model}")
        queries = {name: review_query(version["content"], name) for name in DIMENSIONS}
        if model == RULE_MODEL or body.strategy == "probe" or (is_cloud(model) and not chunks):
            contexts = {name: [] for name in queries}
        elif is_cloud(model):
            if rag.dsn and model_tag(rag.model) in (installed_models() or set()):
                contexts = rag.search(version["project_id"], chunks, queries, limit=3)
            else:
                lookup = {c["id"]: c for c in chunks}
                contexts = {name: [lookup[cid] for cid in keyword_ranks(q, chunks, 3)]
                            for name, q in queries.items()}
        elif isinstance(rag, VectorRAG) and chunks and not rag.dsn:
            raise HTTPException(503, "请先配置 pgvector 与 BGE-M3，或改用规则预审")
        else:
            contexts = rag.search(version["project_id"], chunks, queries)
        with store.connect(write=True) as db:
            rid = add_run(db, version, body.request_id, model, contexts, body.strategy, body.use_memory)
        request.app.state.worker.wakeup.set()
        return {"id": rid}

    @app.get("/api/runs/{rid}")
    def read_run(rid: str):
        with store.connect() as db:
            return require(run_view(db, rid))

    @app.get("/api/runs/{rid}/trace")
    def trace(rid: str):
        with store.connect() as db:
            run = require(run_view(db, rid))
        return JSONResponse({"run_id":rid, "model":run["model"], "strategy":run["strategy"],
                             "status":run["status"], "events":run["trace"], "usage":run["usage"], "evidence_reviews":run["evidence_reviews"]},
                            headers={"Content-Disposition": 'attachment; filename="trace-'+rid+'.json"',
                                     "Cache-Control":"no-store"})

    def progress(rid):
        with store.connect() as db:
            rows = db.execute("SELECT dimension,status,attempts FROM steps WHERE run_id=? ORDER BY rowid",
                              (rid,)).fetchall()
            count = db.execute("SELECT count(*) AS n FROM agent_events WHERE run_id=?", (rid,)).fetchone()["n"]
        if not rows:
            raise HTTPException(404, "审查不存在")
        return {"run": rid, "event_count":count, "steps": [dict(r) for r in rows],
                "done": all(r["status"] in {"failed", "completed"} for r in rows)}

    @app.get("/api/runs/{rid}/events")
    async def events(rid: str, request: Request):
        initial = await run_in_threadpool(progress, rid)

        async def watch():
            previous = None
            snapshot = initial
            ticks = 0
            while not await request.is_disconnected():
                if previous != snapshot:
                    yield "data: " + encode(snapshot) + "\n\n"
                    if snapshot["done"]:
                        break
                    previous = snapshot
                elif ticks % 30 == 0:
                    yield ": ping\n\n"
                ticks += 1
                await asyncio.sleep(.5)
                snapshot = await run_in_threadpool(progress, rid)

        return StreamingResponse(watch(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    @app.post("/api/runs/{rid}/retry/{dimension}", status_code=202)
    def retry(rid: str, dimension: str, request: Request, body: RetryIn | None = None):
        with store.connect() as db:
            step = require(db.execute("""SELECT s.status, r.model FROM steps s JOIN runs r ON r.id=s.run_id
                                      WHERE s.run_id=? AND s.dimension=?""", (rid, dimension)).fetchone())
        if step["status"] == "failed":
            model = step["model"]
            if is_cloud(model):
                verify_cloud(body and body.cloud_consent, model)
            elif not model_ready(model) or (not isinstance(provider, LocalReviewer) and model != provider.model):
                raise HTTPException(503, f"请先下载该记录使用的审查模型 {model}")
            with store.connect(write=True) as db:
                db.execute("UPDATE steps SET status='queued',error=NULL WHERE run_id=? AND dimension=? AND status='failed'",
                           (rid, dimension))
        request.app.state.worker.wakeup.set()
        return {"id": rid}

    @app.put("/api/runs/{rid}/issues/{iid}/proposals/{pid}/evidence")
    def rate_evidence(rid: str, iid: str, pid: str, body: EvidenceRating):
        with store.connect(write=True) as db:
            issue = run_issue(require(run_view(db, rid)), iid)
            proposal = require(next((p for p in issue["proposals"] if p["id"] == pid), None), "意见不存在")
            if not proposal["evidence"]:
                raise HTTPException(422, "没有可复核的引文")
            if body.verdict == "reset":
                db.execute("DELETE FROM evidence_ratings WHERE run_id=? AND issue_id=? AND proposal_id=?",
                           (rid, iid, pid))
            else:
                db.execute("""INSERT INTO evidence_ratings (run_id,issue_id,proposal_id,verdict,updated)
                            VALUES (?,?,?,?,?) ON CONFLICT(run_id,issue_id,proposal_id)
                            DO UPDATE SET verdict=excluded.verdict,updated=excluded.updated""",
                           (rid, iid, pid, body.verdict, utc()))
            if body.verdict in ("contradicts","unrelated"):
                db.execute("UPDATE decisions SET action='evidence',replacement='',updated=? "
                           "WHERE run_id=? AND issue_id=? AND proposal_id=? AND action IN ('edit','accept','resolve')",
                           (utc(),rid,iid,pid))
            return run_view(db, rid)["evidence_reviews"]

    @app.put("/api/runs/{rid}/issues/{iid}/decision")
    def decide(rid: str, iid: str, body: DecisionIn):
        with store.connect(write=True) as db:
            issue = run_issue(require(run_view(db, rid)), iid)
            proposal = next((option for option in issue["proposals"] if option["id"] == body.proposal_id), None)
            if body.proposal_id and proposal is None:
                raise HTTPException(409, "此判断已更新，请刷新后复核")
            if proposal and proposal.get("rating") in ("contradicts","unrelated") and body.action in ("accept","edit","resolve"):
                raise HTTPException(422, "此意见缺乏支持，须先补证或改选意见")
            if issue["conflict"] and body.action in ("accept", "edit", "resolve") and (not proposal or not body.note):
                raise HTTPException(422, "存在分歧，请选择一条意见并填写裁决依据")
            proposed = proposal["replacement"] if proposal else ""
            if body.action == "accept" and not proposed:
                raise HTTPException(422, "请先选择审查建议。没有可直接写入的内容时，请修改后采纳")
            replacement = proposed if body.action == "accept" else body.replacement if body.action == "edit" else ""
            update = utc()
            db.execute("""INSERT INTO decisions VALUES (?,?,?,?,?,?,?)
                          ON CONFLICT(run_id,issue_id) DO UPDATE SET action=excluded.action,note=excluded.note,
                          replacement=excluded.replacement,proposal_id=excluded.proposal_id,updated=excluded.updated""",
                       (rid, iid, body.action, body.note, replacement, body.proposal_id, update))
            return run_issue(run_view(db, rid), iid)

    @app.post("/api/runs/{rid}/preview")
    def preview(rid: str, selected: list[str]):
        with store.connect() as db:
            return revision_preview(require(run_view(db, rid)), selected)

    @app.post("/api/runs/{rid}/revisions", status_code=201)
    def revision(rid: str, body: RevisionIn):
        with store.connect(write=True) as db:
            existing = db.execute("SELECT * FROM versions WHERE source_run=? AND fingerprint=?", (rid, body.token)).fetchone()
            if existing:
                return decode(existing, "content", "changes")
            run = require(run_view(db, rid))
            draft = revision_preview(run, body.selected)
            if draft["token"] != body.token:
                raise HTTPException(409, "审查决定发生变化，请重新预览")
            return add_version(db, run["version"]["project_id"], run["version_id"], draft["content"],
                               draft["changes"], rid, body.token)

    @app.get("/api/projects/{pid}/compare")
    def compare(pid: str, before: str, after: str):
        with store.connect() as db:
            a = require(get_version(db, before))
            b = require(get_version(db, after))
            if a["project_id"] != pid or b["project_id"] != pid:
                raise HTTPException(404, "版本不属于此项目")
            return {"before": a, "after": b, "changes": diff(a["content"], b["content"])}

    def preindex(pid):
        if (not isinstance(rag, VectorRAG) or not rag.dsn
                or model_tag(rag.model) not in (installed_models() or set())):
            return
        from .indexing import prepare
        if external_queue:
            from .jobs import index_project
            try:
                index_project.apply_async(args=[pid], retry=False, expires=1800)
            except Exception:
                # A subsequent search also repairs any missing index entries.
                return
        else:
            prepare(store, rag, pid)

    @app.post("/api/projects/{pid}/documents", status_code=201)
    def create_document(pid: str, body: DocumentIn, background: BackgroundTasks):
        digest = hashlib.sha256(body.content.encode()).hexdigest()
        chunks = chunk_text([("正文", body.content)])
        with store.connect(write=True) as db:
            project_row(db, pid)
            did = add_document(db, pid, body.name, "text", body.url, digest, chunks)
        background.add_task(preindex, pid)
        return {"id": did}

    @app.put("/api/projects/{pid}/upload", status_code=201)
    async def upload(pid: str, request: Request, name: str, background: BackgroundTasks):
        if request.headers.get("content-type") != "application/octet-stream":
            raise HTTPException(415, "请从资料库上传文件")
        data = bytearray()
        async for chunk in request.stream():
            data.extend(chunk)
            if len(data) > MAX_UPLOAD:
                raise HTTPException(413, "文件不能超过 8 MiB")
        docname = name.replace("\\", "/").split("/")[-1][:160]
        try:
            kind, chunks = await run_in_threadpool(parse_document, docname, bytes(data))
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        except Exception:
            raise HTTPException(422, "无法读取文档，请检查文件或使用文字版") from None
        digest = hashlib.sha256(data).hexdigest()
        with store.connect(write=True) as db:
            project_row(db, pid)
            existing = db.execute("SELECT id FROM documents WHERE project_id=? AND name=? AND digest=?",
                                  (pid, docname, digest)).fetchone()
            did = existing["id"] if existing else add_document(db, pid, docname, kind, "", digest, chunks)
        background.add_task(preindex, pid)
        return {"id": did}

    @app.post("/api/projects/{pid}/knowledge", status_code=201)
    def add_knowledge(pid: str, background: BackgroundTasks):
        with store.connect(write=True) as db:
            project_row(db, pid)
            added = import_references(db, pid)
        background.add_task(preindex, pid)
        return {"added": len(added)}

    @app.post("/api/projects/{pid}/search")
    def search(pid: str, body: SearchIn):
        with store.connect() as db:
            project_row(db, pid)
            chunks = retrieve(db, pid)
        if isinstance(rag, VectorRAG) and (not rag.dsn or model_tag(rag.model) not in (installed_models() or set())):
            lookup = {c["id"]: c for c in chunks}
            results = [dict(lookup[cid], similarity=None) for cid in keyword_ranks(body.q, chunks, 6)]
            search_model = "关键词"
        else:
            results = rag.search(pid, chunks, {"query": body.q}, limit=6)["query"]
            search_model = rag.model
        with store.connect() as db:
            active = {chunk["id"] for chunk in retrieve(db, pid)}
        return {"model": search_model, "results": [result for result in results if result["id"] in active]}

    @app.get("/api/projects/{pid}/documents/{did}")
    def document(pid: str, did: str):
        with store.connect() as db:
            row = require(db.execute("SELECT * FROM documents WHERE id=? AND project_id=?", (did, pid)).fetchone())
            chunks = [dict(r) for r in db.execute("SELECT * FROM chunks WHERE document_id=? ORDER BY rowid", (did,))]
            return dict(row, chunks=chunks)

    @app.delete("/api/projects/{pid}/documents/{did}", status_code=204)
    def remove_document(pid: str, did: str):
        with store.connect(write=True) as db:
            ids = [row["id"] for row in db.execute("SELECT id FROM chunks WHERE document_id=?", (did,))]
            if not db.execute("DELETE FROM documents WHERE id=? AND project_id=?", (did, pid)).rowcount:
                raise HTTPException(404, "资料不存在")
        rag.remove(pid, ids)
        return Response(status_code=204)

    @app.get("/api/versions/{vid}/feedback")
    def feedback(vid: str):
        with store.connect() as db:
            require(get_version(db, vid))
            return [decode(row, "data") for row in db.execute(
                "SELECT * FROM feedback WHERE version_id=? ORDER BY rowid DESC", (vid,))]

    @app.post("/api/versions/{vid}/feedback", status_code=201)
    def add_feedback(vid: str, body: FeedbackIn):
        with store.connect(write=True) as db:
            version = require(get_version(db, vid))
            if body.experiment_id and not db.execute(
                "SELECT 1 FROM experiments WHERE id=? AND version_id=?", (body.experiment_id, vid)).fetchone():
                raise HTTPException(422, "只能关联当前版本的实验分析")
            if body.issue_id:
                runs = {row["id"] for row in db.execute("SELECT id FROM runs WHERE version_id=?", (vid,))}
                if version["source_run"]:
                    runs.add(version["source_run"])
                if not any(issue["id"] == body.issue_id for rid in runs for issue in run_view(db, rid)["issues"]):
                    raise HTTPException(422, "反馈只能关联该版本或其来源审查中的风险")
            identity = key()
            db.execute("INSERT INTO feedback VALUES (?,?,?,?,?)",
                       (identity, vid, body.issue_id, encode(body.model_dump()), utc()))
            return {"id": identity}

    @app.get("/api/runs/{rid}/report")
    def export_report(rid: str):
        with store.connect() as db:
            run = require(run_view(db, rid))
            revisions = [decode(r, "content", "changes") for r in db.execute(
                "SELECT * FROM versions WHERE source_run=? ORDER BY number", (rid,))]
            feedback = [decode(r, "data") for r in db.execute("""SELECT f.*,v.number FROM feedback f
                JOIN versions v ON v.id=f.version_id WHERE v.id=? OR v.source_run=? ORDER BY v.number,f.rowid""",
                (run["version_id"], rid))]
            results = experiments.records(db, run["version_id"], rid)
            return Response(make_report(run, revisions, feedback)+experiments.report_section(results), media_type="text/markdown",
                            headers={"Content-Disposition": f'attachment; filename="hypothesislab-{rid}.md"'})

    return app


app = create_app()
