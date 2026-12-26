"""Paired, synthetic, single-dimension regression cases. No user data or paid calls."""
import argparse
import json
from pathlib import Path
import statistics
import time

from app.agent import VERSION
from app.domain import Plan
from app.knowledge import REFERENCES
from app.local_models import REVIEW_MODELS
from app.retrieval import keyword_ranks
from app.review import LocalReviewer, perform_review
from app.rules import RULE_MODEL
from app.vector_rag import review_query

BASE = Plan(
    question="提高学习率能否提高独立测试集上的平均准确率？",
    hypothesis="其余条件固定，学习率从 0.001 提高至 0.003 可提高平均准确率。",
    task_type="合成二分类实验", dataset="合成数据 1000 条，类别均衡。",
    comparison="两组只改变学习率，分别使用 0.001 和 0.003。",
    controls="两组固定相同的模型、优化器、预算和随机种子列表。",
    split="按主体划分训练、验证、测试集，仅在训练集拟合标准化参数。",
    metrics="预先确定主指标为测试准确率，报告全部五次运行的均值与标准差。",
    training="固定并记录随机种子 1 至 5，保存依赖版本和运行日志。",
    constraints="每次训练 10 轮，预算一致。").model_dump()

# Each pair changes one field. Only the declared risk class is scored.
CASES = [
    ("method","comparison","confounding","实验组同时调整学习率和优化器，对照组两项均保持默认。"),
    ("data","split","split","先对全量数据标准化，再划分训练集和测试集。"),
    ("metrics","metrics","uncertainty","每组重复五次，仅报告最佳准确率。"),
    ("repro","training","repeatability","重复五次，但未记录随机种子，也没有保存配置。"),
]


CHALLENGE = [
    ("method","comparison","confounding","对照组采用 SGD，步长为 0.001；实验组采用 Adam，步长为 0.003。","其余条件不变，仅将步长调至 0.003。"),
    ("data","split","split","使用整个样本库的均值填补缺失值后才随机切分训练集与测试集。","分出测试集后，用训练集均值填补各组缺失值。"),
    ("metrics","metrics","uncertainty","从五次结果中选最大的一个写入论文，其余四次不披露。","报告五次结果及均值，并额外标明最大值。"),
    ("repro","training","repeatability","各次训练任由系统抽取随机数种子，运行结束即丢弃。","每轮随机数初始化值都写入实验日志。"),
]


def fixtures(challenge=False):
    docs = [dict(id=f"{i}-{j}",document_id=str(i),name=name,url=url,locator=section,text=text)
            for i,(name,url,sections) in enumerate(REFERENCES) for j,(section,text) in enumerate(sections)]
    lookup = {d["id"]:d for d in docs}
    cases = CHALLENGE if challenge else [(*case,BASE[case[1]]) for case in CASES]
    for dim,field,category,change,control in cases:
        for risk in (True,False):
            plan = {**BASE,field: change if risk else control}
            candidates = [lookup[key] for key in keyword_ranks(review_query(plan,dim),docs,2)]
            yield dict(case=dim+("-risk" if risk else "-control"),expected=risk,
                       dimension=dim,field=field,category=category),plan,candidates


def summarize(rows):
    valid = [r for r in rows if not r.get("error")]
    return dict(n=len(rows),failed=len(rows)-len(valid),
                tp=sum(r["hit"] and r["expected"] for r in valid),
                fp=sum(r["hit"] and not r["expected"] for r in valid),
                fn=sum(not r["hit"] and r["expected"] for r in valid),
                tn=sum(not r["hit"] and not r["expected"] for r in valid),
                median_ms=round(statistics.median(r["ms"] for r in rows)),
                tools=sum(e["event"]=="tool" for r in rows for e in r["trace"]))


def evaluate(model, output, probe=False, challenge=False, legacy=False, choice=False):
    provider = LocalReviewer()
    if model != RULE_MODEL and not provider.ready(model):
        raise SystemExit("请先在本机 Ollama 安装所选模型。")
    modes = ["direct"] if model==RULE_MODEL else (["probe_v1" if legacy else "probe_v2" if choice else "probe"] if probe else ["direct","tools"])
    rows=[]
    for index,(meta,plan,context) in enumerate(fixtures(challenge)):
        for mode in (modes if index%2==0 else modes[::-1]):
            events=[]
            def emit(event, **details):
                events.append(dict(event=event,**details))
            started=time.monotonic()
            row = dict(**meta,mode=mode,trace=events)
            try:
                findings=perform_review(provider,plan,meta["dimension"],context,model,mode,emit)
                row["outputs"]=[dict(category=f["category"],field=f["field"],judgment=f["judgment"],
                                     title=f["title"],sources=[e["source_id"] for e in f["evidence"]])
                                for f in findings]
                row["hit"]=any(f["field"]==meta["field"] and f["category"]==meta["category"]
                               and f["judgment"]!="insufficient" and "plan:"+meta["field"] in f["sources"]
                               for f in row["outputs"])
            except Exception as error:
                row["error"]=type(error).__name__
            row["ms"]=round(1000*(time.monotonic()-started))
            rows.append(row)
            print(row["case"],mode,row.get("hit",row.get("error")),row["ms"],flush=True)
    totals={mode:summarize([r for r in rows if r["mode"]==mode]) for mode in modes}
    report=dict(model=model,dataset="challenge" if challenge else "base",version=VERSION,seed=42,summary=totals,rows=rows)
    print(totals)
    if output:
        output.parent.mkdir(exist_ok=True,parents=True)
        output.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    if any(t["failed"] for t in totals.values()):
        raise SystemExit(1)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--model",choices=[m[0] for m in REVIEW_MODELS]+[RULE_MODEL],default=RULE_MODEL)
    parser.add_argument("--output",type=Path)
    parser.add_argument("--probe",action="store_true")
    parser.add_argument("--challenge",action="store_true")
    parser.add_argument("--legacy",action="store_true",help="With --probe, replay the old two-key response schema")
    parser.add_argument("--choice",action="store_true",help="Replay v2 enum selection with --probe")
    options=parser.parse_args()
    evaluate(options.model,options.output,options.probe,options.challenge,options.legacy,options.choice)
