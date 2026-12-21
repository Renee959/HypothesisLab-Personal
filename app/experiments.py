from pathlib import Path
from hashlib import sha256
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import FileResponse
from starlette.concurrency import run_in_threadpool

from .analysis import MAX_BYTES, compute, parse
from .store import decode, encode, get_version, key, utc


def records(db, vid, rid=None):
    where, args = ("v.id=?", (vid,)) if not rid else ("(v.id=? OR v.source_run=?)", (vid, rid))
    return [decode(row, "summary") for row in db.execute(
        "SELECT e.id,e.version_id,e.name,e.digest,e.summary,e.created,v.number FROM experiments e "
        "JOIN versions v ON v.id=e.version_id WHERE "+where+" ORDER BY e.rowid DESC", args)]


def report_section(results):
    if not results:
        return ""
    lines = ["", "## 结构化实验结果", ""]
    for item in results:
        s = item["summary"]
        lines.extend([f"### v{item['number']} · {s['metric']} · {item['id'][:8]}",
                      f"- 研究假设 {s['hypothesis']}",
                      f"- 来源 {item['name']} · SHA256 {item['digest']}",
                      f"- 设计 {s['design']} · 指标类型 {s['kind']} · 预期方向 {s['direction']}",
                      f"- 共 {s['observed']} 条观测，其中失败 {s['failed']} 条，失败处理 {s['failures']}",
                      "- 先对每个独立单位的重复观测求均值，再按单位等权汇总。"])
        for arm in ("A","B"):
            group = s[arm]
            lines.append(f"- {arm} 组 n={group['n']}，均值 {group['mean']:.6g}，中位数 {group['median']:.6g}")
        lines.append(f"- B−A = {s['delta']:.6g} · {s['trend']}")
        if s["points"] is not None:
            lines.append(f"- 差异 {s['points']:.6g} 个百分点")
        if s["ci"]:
            lines.append(f"- 95% 百分位区间 [{s['ci'][0]:.6g}, {s['ci'][1]:.6g}]，"
                         f"重采样 {s['resamples']} 次，种子 {s['seed']}")
        if s["test"]:
            lines.append(f"- {s['test']} · 双侧 p={s['p']:.6g}")
        lines.extend(["- "+s["limit"], "- 软件版本 "+encode(s["software"]), ""])
    return "\n".join(lines)+"\n"


def routes(store):
    router = APIRouter()

    @router.get("/api/plotly.js", include_in_schema=False)
    def plotly_script():
        import plotly
        return FileResponse(Path(plotly.__file__).parent / "package_data" / "plotly.min.js",
                            media_type="application/javascript")

    @router.get("/api/versions/{vid}/experiments")
    def listing(vid: str):
        with store.connect() as db:
            if not get_version(db, vid):
                raise HTTPException(404, "方案版本不存在")
            return records(db, vid)

    @router.put("/api/versions/{vid}/experiments")
    async def analyze(vid: str, request: Request, name: str = Query(min_length=1, max_length=200),
                      preview: bool = False, metric: str = Query(default="", max_length=240),
                      design: Literal["paired", "independent"] = "paired",
                      direction: Literal["up", "down"] = "up",
                      kind: Literal["continuous", "binary", "proportion"] = "continuous",
                      failures: Literal["reject", "zero"] = "reject"):
        def read_version():
            with store.connect() as db:
                return get_version(db, vid)
        version = await run_in_threadpool(read_version)
        if not version:
            raise HTTPException(404, "方案版本不存在")
        raw = bytearray()
        async for block in request.stream():
            if len(raw)+len(block)>MAX_BYTES:
                raise HTTPException(413, "结果文件上限为 4 MiB")
            raw.extend(block)

        def process():
            try:
                rows = parse(name, bytes(raw))
            except ValueError as error:
                raise HTTPException(422, str(error)[:300]) from None
            except Exception:
                raise HTTPException(422, "无法解析文件，请检查工作表或 CSV 格式") from None
            metrics = sorted({r["metric"] for r in rows})
            if preview:
                return {"metrics": metrics, "observations": len(rows), "sample": rows[:4]}
            if not metric and len(metrics)>1:
                raise HTTPException(422, "请选择一个指标")
            params = dict(metric=metric or metrics[0], design=design, direction=direction, kind=kind, failures=failures)
            ident = (vid, sha256(raw).hexdigest(), encode(params))
            lookup = "SELECT id FROM experiments WHERE version_id=? AND digest=? AND params=?"
            with store.connect() as db:
                hit = db.execute(lookup, ident).fetchone()
                if hit:
                    return {"id": hit["id"], "reused": True}
            try:
                result = compute(rows, **params)
            except ValueError as exc:
                raise HTTPException(422, str(exc)[:300]) from None
            result["hypothesis"] = version["content"]["hypothesis"]
            eid = key()
            with store.connect(write=True) as db:
                hit = db.execute(lookup, ident).fetchone()
                if hit:
                    return {"id": hit["id"], "reused": True}
                db.execute("INSERT INTO experiments (id,version_id,digest,params,name,content,summary,created) "
                           "VALUES (?,?,?,?,?,?,?,?)",
                           (eid, *ident, Path(name).name, encode(rows), encode(result), utc()))
            return {"id": eid, "reused": False}
        return await run_in_threadpool(process)

    return router
