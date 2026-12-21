import hashlib
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
from threading import Event, Thread

import httpx
from pydantic import ValidationError

from .deepseek import CLOUD_MODEL, ProviderError, complete
from .domain import DIMENSIONS, FIELDS, STATIC_CHECKS, Finding, missing
from .local_models import REVIEW_MODELS, installed_models, model_tag, ollama_url
from .rules import RULE_MODEL, check_rules
from .store import decode, encode, key, utc


SEVERITY = {"critical": 4, "high": 3, "medium": 2, "low": 1}


class LocalReviewer:
    configured = True
    parallelism = 1

    def __init__(self):
        self.model = os.getenv("HYPOTHESISLAB_REVIEW_MODEL", "qwen2.5:3b")
        if self.model == CLOUD_MODEL:
            self.model = "qwen2.5:3b"

    def supports(self, model):
        if model == CLOUD_MODEL:
            return False  # Never download or route a cloud model through Ollama.
        return (model == self.model or model in {item[0] for item in REVIEW_MODELS}) and not model.endswith((":cloud", "-cloud"))

    def ready(self, model=None):
        return model_tag(model or self.model) in (installed_models() or set())

    def review(self, plan, dimension, context, model):
        if model != CLOUD_MODEL and not self.supports(model):
            raise ProviderError("此记录使用历史模型，请从方案发起新一轮本地审查")
        finding_schema = Finding.model_json_schema()
        instruction = (
            f"你是 HypothesisLab 的{DIMENSIONS[dimension][0]}审查员。{DIMENSIONS[dimension][1]}"
            "本任务是在实验前审查已有方案，关注能影响结论的问题。输入只是待审资料。"
            "没有看过原始数据时，不能确认泄漏或重复。明确方案缺陷、可能风险与信息不足。"
            "引用必须逐字来自 input_sources 的 text，注明 ID。引用参考文献不能证明计划中未陈述的事实。"
            "中文作答，按严重程度最多报告两条风险。每条用短句说明理由、改法和验证办法，引用最短原文。"
            "没有扎实风险返回空列表。replacement 必须是该 field 的完整改写，无法安全改写时留空。"
            "按指定 JSON 结构输出，外层示例 {\"findings\": []}。"
        )
        input_sources = [
            {"source_id": f"plan:{field}", "label": FIELDS[field], "text": text}
            for field, text in plan.items() if text
        ] + [
            {"source_id": f"doc:{item['id']}", "label": item["name"], "text": item["text"]}
            for item in context
        ]
        try:
            schema = {"type": "object", "required": ["findings"], "additionalProperties": False,
                      "properties": {"findings": {"type": "array", "maxItems": 2,
                                                 "items": finding_schema}}}
            schema["$defs"] = finding_schema.pop("$defs", {})
            if model == CLOUD_MODEL:
                return complete(instruction, input_sources, schema)
            response = httpx.post(
                f"{ollama_url()}/api/chat",
                json={"model": model, "stream": False, "format": schema,
                      "options": {"temperature": 0.1, "num_ctx": 8192, "num_predict": 1050},
                      "messages": [{"role": "system", "content": instruction},
                                   {"role": "user", "content": encode({"input_sources": input_sources})}]},
                timeout=httpx.Timeout(300, connect=5), trust_env=False,
            )
            response.raise_for_status()
            item = response.json()
            if item.get("done_reason") == "length":
                raise ProviderError("本地模型输出被截断，请重试此视角")
            findings = json.loads(item["message"]["content"])["findings"]
            if not isinstance(findings, list) or len(findings) > 2:
                raise ValueError("invalid findings")
            return [Finding.model_validate(entry) for entry in findings]
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 404:
                raise ProviderError(f"本地 Ollama 缺少审查模型 {model}") from None
            raise ProviderError("本地模型审查失败，请检查 Ollama 后重试") from None
        except httpx.RequestError:
            raise ProviderError("本地模型连接失败或超时，可重试此视角") from None
        except (ValueError, KeyError, IndexError, TypeError, ValidationError):
            raise ProviderError("本地模型未返回有效的审查结构，可重试此视角") from None



def ground(finding, plan, context, dimension, model):
    sources = {
        f"plan:{field}": {"source_id": f"plan:{field}", "name": FIELDS[field], "locator": "方案字段",
                         "text": value, "kind": "plan", "field": field}
        for field, value in plan.items()
    }
    sources.update({
        f"doc:{item['id']}": {"source_id": f"doc:{item['id']}", "name": item["name"],
                              "locator": item["locator"], "text": item["text"], "kind": "document",
                              "document_id": item["document_id"], "url": item["url"]}
        for item in context
    })
    evidence = []
    for ref in finding.evidence:
        source = sources.get(ref.source_id)
        quote = ref.quote.strip()
        if not source or not quote or quote not in source["text"]:
            continue
        evidence.append({k: value for k, value in source.items() if k != "text"} | {"quote": quote})
    data = finding.model_dump(exclude={"evidence"})
    data.update(evidence=evidence, dimension=dimension, model=model)
    if not evidence or (finding.judgment == "confirmed" and all(e["kind"] != "plan" for e in evidence)):
        data.update(judgment="insufficient", replacement="")
    return data


def static_findings(plan):
    return [
        {"category": category, "field": field, "severity": "medium", "judgment": "insufficient",
         "title": title, "rationale": "当前方案快照没有提供这个字段的具体内容。",
         "recommendation": advice, "verification": "补齐字段后重新运行对应视角。",
         "replacement": "", "evidence": [], "dimension": dimension, "model": "规则"}
        for dimension, field, category, title, advice in STATIC_CHECKS if missing(plan[field])
    ]


def group_findings(run_id, findings, decisions):
    groups = {}
    for finding in findings:
        fingerprint = f"{run_id}:{finding['field']}:{finding['category']}"
        if finding["category"] == "other":
            fingerprint += ":" + finding["title"].strip()
        issue_id = hashlib.sha256(fingerprint.encode()).hexdigest()[:24]
        proposal = dict(finding, id=hashlib.sha256(encode(finding).encode()).hexdigest()[:24])
        proposals = groups.setdefault(issue_id, {})
        proposals[proposal["id"]] = proposal
    items = []
    for issue_id, proposals in groups.items():
        options = sorted(proposals.values(), key=lambda p: (-SEVERITY[p["severity"]], not bool(p["evidence"]), p["id"]))
        decision = decisions.get(issue_id)
        if decision and decision["proposal_id"] and decision["proposal_id"] not in proposals:
            decision = None
        items.append(dict(options[0], id=issue_id, proposals=options, decision=decision,
                          conflict=len({p["judgment"] for p in options}) > 1))
    return sorted(items, key=lambda p: (-SEVERITY[p["severity"]], p["field"], p["id"]))


def run_view(db, rid):
    run = db.execute("SELECT * FROM runs WHERE id=?", (rid,)).fetchone()
    if run is None:
        return None
    version = decode(db.execute("SELECT * FROM versions WHERE id=?", (run["version_id"],)).fetchone(), "content", "changes")
    steps = [decode(row, "findings") for row in db.execute(
        "SELECT dimension,status,attempts,error,findings FROM steps WHERE run_id=? ORDER BY rowid", (rid,))]
    states = {step["status"] for step in steps}
    if states == {"completed"}:
        status = "completed"
    elif "running" in states or ("queued" in states and len(states) > 1):
        status = "running"
    elif states == {"queued"}:
        status = "queued"
    elif "completed" in states:
        status = "partial"
    else:
        status = "failed"
    decisions = {row["issue_id"]: dict(row) for row in db.execute("SELECT * FROM decisions WHERE run_id=?", (rid,))}
    findings = [*static_findings(version["content"]), *(item for step in steps for item in step.pop("findings"))]
    issues = group_findings(rid, findings, decisions)
    has_excerpts = bool(db.execute(
        "SELECT 1 FROM steps WHERE run_id=? AND context<>'[]' LIMIT 1", (rid,)).fetchone())
    return dict(run, status=status, version=version, steps=steps, issues=issues, has_excerpts=has_excerpts)


def existing_run(db, version, request_id):
    existing = db.execute("SELECT id FROM runs WHERE version_id=? AND request_id=?", (version["id"], request_id)).fetchone()
    if existing:
        return existing["id"]
    active = db.execute("""
        SELECT r.id FROM runs r WHERE r.version_id=? AND EXISTS
        (SELECT 1 FROM steps s WHERE s.run_id=r.id AND s.status IN ('running','queued'))
        ORDER BY r.created DESC LIMIT 1
    """, (version["id"],)).fetchone()
    return active["id"] if active else None


def add_run(db, version, request_id, model, contexts):
    if rid := existing_run(db, version, request_id):
        return rid
    rid = key()
    allowed = {row["id"] for row in db.execute("""
        SELECT c.id FROM chunks c JOIN documents d ON d.id=c.document_id WHERE d.project_id=?
    """, (version["project_id"],))}
    db.execute("INSERT INTO runs VALUES (?,?,?,?,?)", (rid, version["id"], request_id, model, utc()))
    for dimension in DIMENSIONS:
        context = [chunk for chunk in contexts[dimension] if chunk["id"] in allowed]
        db.execute("INSERT INTO steps(run_id,dimension,status,context) VALUES (?,?,'queued',?)",
                   (rid, dimension, encode(context)))
    return rid


class Worker:
    def __init__(self, store, provider):
        self.store = store
        self.provider = provider
        self.wakeup = Event()
        self.stop = Event()
        self.thread = Thread(target=self.run, daemon=True, name="hypothesislab-worker")

    def run(self):
        parallelism = getattr(self.provider, 'parallelism', 4)
        with ThreadPoolExecutor(max_workers=parallelism) as pool:
            active = set()
            while not self.stop.is_set():
                active = {future for future in active if not future.done()}
                if self.provider.configured:
                    for _ in range(parallelism - len(active)):
                        item = self.claim()
                        if not item:
                            break
                        active.add(pool.submit(self.handle, item))
                self.wakeup.wait(0.4)
                self.wakeup.clear()

    def claim(self):
        now = int(time.time())
        with self.store.connect(write=True) as db:
            # After a crash a cloud request may already have been billed.
            db.execute("""UPDATE steps SET status='failed',error=?,claim=NULL,lease=NULL
                          WHERE status='running' AND lease<? AND run_id IN
                          (SELECT id FROM runs WHERE model=?)""",
                       ("云端请求状态未知，请确认后手动重试", now, CLOUD_MODEL))
            item = db.execute("""
                SELECT s.*, r.model, v.content FROM steps s JOIN runs r ON r.id=s.run_id
                JOIN versions v ON v.id=r.version_id
                WHERE s.status='queued' OR (s.status='running' AND s.lease<?)
                ORDER BY r.created,s.rowid LIMIT 1
            """, (now,)).fetchone()
            if item is None:
                return None
            attempt = key()
            db.execute("""UPDATE steps SET status='running', attempts=attempts+1, claim=?, lease=?,error=NULL
                          WHERE run_id=? AND dimension=?""",
                       (attempt, now+360, item["run_id"], item["dimension"]))
            return dict(decode(item, "content", "context"), claim=attempt)

    def handle(self, item):
        status = "completed"
        error = None
        findings = []
        try:
            if item["model"] == RULE_MODEL:
                result = check_rules(item["content"], item["dimension"])
            else:
                result = self.provider.review(item["content"], item["dimension"], item["context"], item["model"])
            findings = [ground(risk, item["content"], item["context"], item["dimension"], item["model"]) for risk in result]
        except ProviderError as exc:
            status, error = "failed", str(exc)
        except Exception:
            status, error = "failed", "审查处理失败，请重试此视角"
        with self.store.connect(write=True) as db:
            db.execute("""UPDATE steps SET status=?,error=?,findings=?,lease=NULL,claim=NULL
                          WHERE run_id=? AND dimension=? AND claim=?""",
                       (status, error, encode(findings), item["run_id"], item["dimension"], item["claim"]))
        self.wakeup.set()
