"""Locked synthetic challenge set and independent, label-blind second pass."""
import csv
import json
import random
import hashlib
import time
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from app.deepseek import BUPT_DEFAULT_MODEL, BUPT_PREFIX, selected_model, _call, ProviderError

ROOT = Path(__file__).parent
ROLES = ["method","data","metrics","repro"]
FIELDS = ["comparison","split","metrics","training"]
MODEL = BUPT_PREFIX + BUPT_DEFAULT_MODEL
RUBRIC = ("只判断明确写出的风险，未提及细节不算问题。按下列顺序分别判0无或1有："
          "方法=对照同时修改多个变量导致归因混杂；数据=训练测试污染、未来泄漏或测试调参；"
          "指标=与研究目标的量或聚合方式不匹配；复现=明确缺失版本、参数或种子等记录。"
          "四项独立，不要因一项风险推断其他项。")

def dataset():
    with (ROOT/'scenarios.tsv').open(encoding='utf8') as f:
        reader = csv.reader(f, delimiter='\t')
        next(reader)
        cases = []
        for n, row in enumerate(reader):
            assert len(row)==14
            task, question = row[:2]
            for variant in range(6):
                fields = row[2:6]
                patch = ['-']*4
                if variant==5:
                    patch=row[10:]
                elif variant:
                    patch[variant-1]=row[5+variant]
                changed = [i for i,x in enumerate(patch) if x!='-']
                for i in changed:
                    fields[i]=patch[i]
                cases.append(dict(task=task,plan={'question':question,**dict(zip(FIELDS,fields))},
                                  gold=[ROLES[i] for i in changed],partition='dev' if n<7 else 'holdout'))
    random.Random(421).shuffle(cases)
    for i,c in enumerate(cases):
        c['id']=f'H{i+1:02d}'
    assert len({str(c['plan']) for c in cases})==60
    return cases

def digest(obj):
    return hashlib.sha256(json.dumps(obj,sort_keys=True,ensure_ascii=False).encode()).hexdigest()

def request(system,plans,temperature,limit):
    assert selected_model()==MODEL
    payload={'model':BUPT_DEFAULT_MODEL,'stream':False,'temperature':temperature,'max_tokens':limit,
             'response_format':{'type':'json_object'},'thinking':{'type':'disabled'},
             'messages':[{'role':'system','content':system},{'role':'user','content':json.dumps(plans,ensure_ascii=False)}]}
    start=time.monotonic()
    result={'ms':None,'tokens':None,'ok':False}
    try:
        r=_call('/chat/completions',payload,model=MODEL)
        result['tokens']=r.get('usage',{}).get('total_tokens')
        ch=r['choices'][0]
        answers=json.loads(ch['message']['content'])
        if ch['finish_reason']=='stop' and isinstance(answers,dict) and set(answers)==set(plans):
            result.update(ok=True,answers=answers)
    except ProviderError as e:
        result['error']=str(e)
    except (ValueError,IndexError,KeyError,TypeError):
        result['error']='invalid JSON'
    result['ms']=round((time.monotonic()-start)*1000)
    return result

def blind():
    cases=dataset()
    out=ROOT/'results'/'blind-v2.json'
    prompt=RUBRIC+'只输出JSON对象，键是输入编号，值是四位二进制字符串，例如 "0100"。'
    state=json.loads(out.read_text('utf8')) if out.exists() else dict(model=MODEL,digest=digest(cases),labels={},calls=[])
    assert state['digest']==digest(cases)
    pending=[x for x in cases if x['id'] not in state['labels']]
    groups=[pending[i:i+6] for i in range(0,len(pending),6)]
    def run(group):
        plans={x['id']:x['plan'] for x in group}
        return request(prompt,plans,0,4096)
    with ThreadPoolExecutor(max_workers=2) as pool:
        for row in pool.map(run,groups):
            for key,v in row.pop('answers',{}).items():
                if isinstance(v,str) and len(v)==4 and set(v)<={'0','1'}:
                    state['labels'][key]=[k for k,b in zip(ROLES,v) if b=='1']
            state['calls'].append(row)
            out.write_text(json.dumps(state,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
            print(len(state['labels']),row,flush=True)
    print('disagreements',[c['id'] for c in cases if c['gold']!=state['labels'].get(c['id'])])

if __name__=='__main__':
    import sys
    if sys.argv[1:]==['--blind-paid']:
        blind()
    else:
        print(len(dataset()),digest(dataset()))
