"""Explicit paid smoke test of the real four-role Worker prompts on synthetic inputs."""
import subprocess
import sys
import json
from concurrent.futures import ThreadPoolExecutor
from .study import ROOT, MODEL, digest, selected_model, _call, BUPT_DEFAULT_MODEL

def adapter(prompt,answers=None):
    data=json.dumps(dict(prompt=prompt,answers=answers or {})).encode()
    return json.loads(subprocess.check_output(["node","tests/review-probe.mjs"],input=data,cwd=ROOT.parent/"web-workbench"))

def request(body):
    assert selected_model()==MODEL
    assert all(k not in body for k in ("apiKey","gold","labels"))
    try:
        response=_call("/chat/completions",{**body,"model":BUPT_DEFAULT_MODEL},model=MODEL)
        return dict(choices=response["choices"],usage=response.get("usage",{}))
    except Exception as e:
        print("Failed",type(e).__name__,flush=True)
        return None

def run(prompt):
    path=ROOT/"results"/("worker-"+prompt+".json")
    if path.exists():
        raise ValueError("Preserve previous run, use a fresh checkout")
    rows=adapter(prompt)
    assert len(rows)==20 and all(len(r["payloads"])==4 for r in rows)
    answers={}
    with ThreadPoolExecutor(max_workers=4) as pool:
        for r in rows:
            out=list(pool.map(request,r["payloads"]))
            answers[r["id"]]=out
            print(r["id"],sum(bool(x) for x in out),flush=True)
            if not any(out):
                raise RuntimeError("Gateway unavailable")
    result=adapter(prompt,answers)
    for r,b in zip(result,rows,strict=True):
        bodies=r.pop("payloads")
        assert bodies==b["payloads"]
        r["inputs"]=digest([x["messages"][1] for x in bodies])
        r["finish"]=[(x["choices"][0].get("finish_reason") if x else "request_error") for x in answers[r["id"]]]
        r["tokens"]=sum((x or {}).get("usage",{}).get("total_tokens",0) for x in answers[r["id"]])
    path.write_text(json.dumps(dict(prompt=prompt,model=MODEL,rows=result),ensure_ascii=False,indent=2)+"\n",encoding="utf8")

def tally(rows, paired=None):
    tp=fp=fn=tn=fail=0
    for row in rows:
        for k in ("method","data","metrics","repro"):
            if paired is not None and k in paired[row["id"]]["failed"]:
                continue
            if k in row["failed"]:
                if paired is None:
                    fail+=1
            elif k in row["pred"]:
                if k in row["gold"]:
                    tp+=1
                else:
                    fp+=1
            elif k in row["gold"]:
                fn+=1
            else:
                tn+=1
    def ratio(a,b):
        return round(a/b,5) if b else None
    return dict(tp=tp,fp=fp,fn=fn,tn=tn,failed=fail,precision=ratio(tp,tp+fp),
                recall=ratio(tp,tp+fn),f1=ratio(2*tp,2*tp+fp+fn),
                accuracy=ratio(tp+tn,tp+tn+fp+fn),correct=tp+tn,total=tp+tn+fp+fn+fail)


def comparison(candidate="v3"):
    runs=[json.loads((ROOT/"results"/("worker-"+v+".json")).read_text("utf8")) for v in ("v2",candidate)]
    assert runs[0]["model"]==runs[1]["model"]
    left,right=[r["rows"] for r in runs]
    assert len(left)==len(right)==len({r["id"] for r in left})==20
    assert all(all(x[k]==y[k] for k in ("id","gold","inputs")) for x,y in zip(left,right))
    return {run["prompt"]:dict(full=tally(run["rows"]),
                common=tally(run["rows"],{x["id"]:x for x in runs[1-i]["rows"]}),
                tokens=sum(x["tokens"] for x in run["rows"]))
            for i,run in enumerate(runs)}


def release():
    comparison("v3")
    pair=comparison("v4")
    data={}
    for v in ("v2","v3","v4"):
        record=json.loads((ROOT/"results"/("worker-"+v+".json")).read_text("utf8"))
        rows=record["rows"]
        data[v]=dict(full=tally(rows),tokens=sum(x["tokens"] for x in rows),
                      cases=[{k:r[k] for k in ("id","gold","pred","failed")} for r in rows])
    return "// Generated with python -m benchmarks.review_probe --export\nexport const probe="+json.dumps(
        dict(runs=data,paired={k:r["common"] for k,r in pair.items()}),separators=(",",":"))+";\n"


if __name__=="__main__":
    if sys.argv[1:]==["--export"]:
        (ROOT.parent/"web-workbench/client/assets/probe-summary.js").write_text(release(),encoding="utf8",newline="\n")
        raise SystemExit(0)
    if sys.argv[1:]==["--compare"]:
        print(json.dumps({k:comparison(k) for k in ("v3","v4")},indent=2))
        raise SystemExit(0)
    if len(sys.argv)!=3 or sys.argv[1]!="--paid" or sys.argv[2] not in {"v2","v3","v4"}:
        raise SystemExit("Explicit opt-in required: --paid v2, --paid v3 or --paid v4")
    run(sys.argv[2])
