"""Build a self-contained, shareable view of the synthetic evaluation only."""
from pathlib import Path
from html import escape
import json
import sys

from benchmarks.review import fixtures

ROOT = Path(__file__).parent / "results"
NAMES = {"method":"方法归因","data":"数据划分","metrics":"指标报告","repro":"复现设置"}
EVENT = {"start":"开始","plan":"选择","tool":"执行","verify":"核验","rejected":"拒绝参数",
         "plan_error":"计划无效","rules":"规则","stop":"停止","probe":"选择证据","generate":"审查输出"}
LABELS = {"direct":"直接审查","tools":"工具取证","probe":"双字段核查","choice":"编号核查","single":"单句绑定","rules":"规则预审"}


def read(filename, mode=None):
    data=json.loads((ROOT/(filename+".json")).read_text("utf8"))
    mode=mode or next(iter(data["summary"]))
    return data["summary"][mode],{r["case"]:r for r in data["rows"] if r["mode"]==mode}


def timeline(row):
    steps=[]
    for event in row["trace"]:
        kind=event["event"]
        extra=event.get("tool") or event.get("reason") or event.get("verdict") or ""
        if kind=="verify":
            extra=f'原文命中 {event["verified"]}/{event["submitted"]}'
        if kind=="tool":
            extra+=f' · 返回 {event["count"]} 条'
        steps.append(escape(EVENT.get(kind,kind)+" "+extra))
    return " → ".join(steps)


def section(challenge):
    dataset="challenge" if challenge else "base"
    modes={"direct": read("qwen-1.5b","direct"),"tools": read("qwen-1.5b","tools")} if not challenge else {}
    for key in ("probe","choice","single","rules"):
        modes[key]=read(key+"-"+dataset)
    result=['<section><h2>'+("02  改写样本" if challenge else "01  基础样本")+'</h2>',
            '<p>每组包含 4 条风险和 4 条对照，按指定字段、类别和原句引用共同判定。</p>',
            '<div class="grid"><table><thead><tr><th>策略</th><th>风险命中</th><th>对照误报</th><th>未命中</th><th>耗时中位数</th></tr></thead><tbody>']
    for key,(s,_) in modes.items():
        assert s["n"]==8 and not s["failed"]
        result.append(f'<tr><td>{LABELS[key]}</td><td>{s["tp"]} / 4</td><td>{s["fp"]} / 4</td><td>{s["fn"]}</td><td>{s["median_ms"]/1000:.3f} s</td></tr>')
    result.append('</tbody></table></div><h3>逐条检查</h3>')
    for meta,plan,_ in fixtures(challenge):
        field=meta["field"]
        name=meta["case"]
        result.append(f'<details><summary>{NAMES[meta["dimension"]]} · {"风险" if meta["expected"] else "对照"}　{escape(plan[field])}</summary>')
        result.append(f'<p>目标字段 {field} · 类别 {meta["category"]}</p>')
        for key,(_,rows) in modes.items():
            row=rows[name]
            label=("命中" if row["hit"] else "漏报") if row["expected"] else ("误报" if row["hit"] else "未报目标风险")
            result.append(f'<article><b>{LABELS[key]}　{label}　{row["ms"]/1000:.2f} s</b><p>{timeline(row)}</p>')
            for item in row["outputs"]:
                result.append('<small>'+escape(item["title"]+" · "+item["field"]+" / "+item["category"]+" · "+item["judgment"])+'</small>')
            result.append('</article>')
        result.append('</details>')
    return ''.join(result)+'</section>'


def render():
    return """<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>HypothesisLab · 本地模型评测</title>
<style>*{box-sizing:border-box}body{background:#f5f7fa;color:#1d3047;font:15px/1.7 system-ui,"Microsoft YaHei",sans-serif;margin:auto;max-width:990px;padding:5vw 4vw}header{border-top:4px solid #275386;padding-top:18px}header b,small{color:#31577d;display:block}h1{font-size:clamp(24px,4vw,38px);line-height:1.35;margin:12px 0}section{background:white;border:1px solid #d5e0ec;margin:22px 0;padding:clamp(16px,3vw,32px)}h2{font-size:21px;margin:0}p{color:#536478}table{width:100%;border-collapse:collapse;min-width:545px}th,td{border-bottom:1px solid #dce4ed;padding:10px;text-align:right;font-variant-numeric:tabular-nums}th{background:#edf3f8}td:first-child,th:first-child{text-align:left}.grid{overflow:auto}details{border-top:1px solid #dce4ed;padding:12px 0;overflow-wrap:anywhere}summary{cursor:pointer}article{border-left:3px solid #6389ae;padding-left:16px;margin:16px 0}article p{font-size:13px;margin:3px 0}</style>
<header><b>HypothesisLab　/　LOCAL EVALUATION　·　Qwen2.5 1.5B</b>
<h1>工具调用能带来可核验的审查意见吗？</h1>
<p>本机回归记录。单句绑定在改写组命中 3/4，也误报 3/4，建议仅作为人工复核线索。展开样本可查看工具、停止原因、输出标签和引用核验。规则补检与模型输出分开计分。用时按单个视角统计，包含可能的冷启动，0.000 s 表示低于记录精度。</p></header>"""+section(False)+section(True)+"""
<footer>两组均为合成数据，基础组覆盖现有规则，改写组用于诊断。定向核查仅检查预先指定的四种风险，任务难度与开放审查不同。未报目标风险可能来自弃答或证据不足。此记录不能估算真实用户场景中的准确率。</footer></html>"""


if __name__=="__main__":
    dest = Path(sys.argv[1])
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(render(),encoding="utf8")
