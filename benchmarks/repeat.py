"""Paired, repeated architecture probe. Batches share one instruction, plan schema and model."""
import sys
import json
import subprocess
import time
from .study import ROOT, MODEL, ROLES, RUBRIC, dataset, digest, request

PILOT = ['H19','H24','H33','H35','H37','H56']
IDS = [c['id'] for c in dataset() if c['partition']=='holdout' and c['gold']]
ORDER = [('joint','fixed','dynamic'),('fixed','dynamic','joint'),('dynamic','joint','fixed')]
FILE = ROOT/'results'/'heldout-v2.json'
PROMPT = RUBRIC+'本次仅回答以下位置，顺序为：{}。只返回JSON对象，键为给定编号，值为相应位数的01字符串，不输出分析。'

def schedule():
    cases=dataset()
    children=[next(c for c in cases if c['id']==i) for i in IDS]
    parents={c['task']:c for c in cases if not c['gold']}
    assert all(c['partition']=='holdout' for c in children)
    # The benchmark uses production field dependencies with no documents or tools.
    items=[(parents[c['task']]['plan'],c['plan']) for c in children]
    script="""
    import {planReview,flowVersion} from './web-workbench/client/assets/planner.js';
    import fs from 'node:fs';
    const out=JSON.parse(fs.readFileSync(0,'utf8')).map(([a,b])=>{
      const parent={id:'p',project_id:'study',content:a,number:1};
      const start=planReview([],parent,'DeepSeek',[]);
      const prev={version:parent,version_id:'p',flowVersion,model:'DeepSeek',materials:[],
        steps:start.steps.map(s=>({...s,status:'completed'}))};
      return planReview([prev],{...parent,id:'c',parent_id:'p',content:b},'DeepSeek',[])
        .steps.filter(s=>!s.reused).map(s=>s.dimension);
    });
    console.log(JSON.stringify(out));"""
    masks=json.loads(subprocess.check_output(['node','--input-type=module','-e',script],
                         input=json.dumps(items).encode(),cwd=ROOT.parent))
    return children,parents,dict(zip(IDS,masks))

def evaluate_batch(plans,roles):
    # Neutral aliases prevent exposure of benchmark IDs to the provider.
    aliases={str(i+1):key for i,key in enumerate(plans)}
    content={i:plans[k] for i,k in aliases.items()}
    row=request(PROMPT.format('、'.join(roles)),content,.25,4096)
    row.update(roles=roles,ids=list(plans))
    parsed={}
    for alias,bits in row.pop('answers',{}).items():
        if isinstance(bits,str) and len(bits)==len(roles) and set(bits)<={'0','1'}:
            parsed[aliases[alias]]=dict(zip(roles,map(int,bits)))
    row['ok']=len(parsed)==len(plans)
    return row,parsed

def measure(trial,mode,cases,parents,masks,baseline):
    plans={c['id']:c['plan'] for c in (parents.values() if mode=='parent' else cases)}
    pred={k:{} for k in plans}
    calls=[]
    for roles in ([ROLES] if mode=='joint' else [[r] for r in ROLES]):
        batch=plans
        if mode=='dynamic':
            batch={k:v for k,v in plans.items() if roles[0] in masks[k]}
            for c in cases:
                if c['id'] not in batch:
                    val=baseline[parents[c['task']]['id']].get(roles[0])
                    if val is not None:
                        pred[c['id']][roles[0]]=val
        if batch:
            row,answers=evaluate_batch(batch,roles)
            calls.append(row)
            for i,a in answers.items():
                pred[i].update(a)
    return dict(trial=trial,mode=mode,calls=calls,answers=pred)

def metrics(row,labels):
    tp=fp=fn=tn=failed=0
    for key,values in row['answers'].items():
        for role in ROLES:
            actual=role in labels[key]
            if role not in values:failed+=1
            elif values[role] and actual:tp+=1
            elif values[role]:fp+=1
            elif actual:fn+=1
            else:tn+=1
    denom=2*tp+fp+fn
    calls=row['calls']
    return dict(tp=tp,fp=fp,fn=fn,tn=tn,failed=failed,f1=round(2*tp/denom,4) if denom else None,
                tokens=sum(c['tokens'] for c in calls) if all(c['tokens'] is not None for c in calls) else None,
                ms=sum(c['ms'] for c in calls),calls=len(calls))

def main(path=FILE):
    cases,parents,masks=schedule()
    parents={c['task']:parents[c['task']] for c in cases}
    labels={c['id']:c['gold'] for c in dataset()}
    meta=dict(model=MODEL,temperature=.25,limit=4096,ids=IDS,order=[list(x) for x in ORDER],
              digest=digest(dataset()),prompt=digest(PROMPT),masks=masks)
    state=json.loads(path.read_text('utf8')) if path.exists() else dict(config=meta,rows=[])
    assert state['config']==meta
    for trial,order in enumerate(ORDER,1):
        baseline={}
        for mode in ('parent',*order):
            record=next((r for r in state['rows'] if r['mode']==mode and r['trial']==trial),None)
            if not record:
                record=measure(trial,mode,cases,parents,masks,baseline)
                record['summary']=metrics(record,labels)
                state['rows'].append(record)
                path.write_text(json.dumps(state,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
            if mode=='parent':baseline=record['answers']
            print(trial,mode,record['summary'],flush=True)
            if not any(r['ok'] for r in record['calls']):raise RuntimeError('No valid batch; stop')

if __name__=='__main__':
    if sys.argv[1:]==['--run-paid']:main()
    elif sys.argv[1:]==['--pilot-paid']:
        IDS=PILOT
        main(ROOT/'results'/'repeated-v2.json')
    else:print(schedule()[2])
