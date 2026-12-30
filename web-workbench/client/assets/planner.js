import {arbitrate,unsupported} from './arbitration.js';
const depends={
 method:['question','hypothesis','task_type','comparison','controls','dataset','split','training','metrics'],
 data:['question','task_type','dataset','split','controls','comparison'],
 metrics:['question','hypothesis','task_type','metrics','comparison','dataset','split'],
 repro:['question','task_type','dataset','split','training','constraints','controls','comparison']
};
// People often write leakage or reporting choices in the training notes.
// Consider both sides of an edit so deleting a risk also clears its stale finding.
const mentions={
 method:/对照组|基线模型|混杂|同时(?:调整|改变|更换)|归因|confound|baseline/i,
 data:/测试集|测试数据|留出集|泄漏|跨集|同一(?:用户|患者|说话人)|test set|holdout|leakage/i,
 metrics:/选择性报告|(?:只|仅)(?:报告|保留|记录|取)|主指标|宏平均|微平均|cherry.pick/i,
 repro:/随机种子|运行配置|环境版本|依赖版本|复现环境|random seed/i
};
function affects(role,k,before,after){
 return depends[role].includes(k)||[before,after].some(t=>mentions[role].test(t||''));
}
export const flowVersion='review-4';
export function markSharing(items,allowed,model){
 return items.map(x=>({...x,shared:model==='DeepSeek'&&Boolean(allowed?.some(y=>y.source_id===x.source_id&&y.text===x.text&&y.roles.join()===x.roles.join()))}));
}
const only=(items,key)=>items.filter(x=>x.roles.includes(key));
const signature=(items,key)=>JSON.stringify(only(items,key).map(x=>[x.source_id,x.document_id,x.name,x.locator,x.text,x.detail,!!x.shared]));
// Durable decisions are already part of account snapshots. Read only this
// project's direct ancestors. Retain metadata, never send notes to a provider.
export function recall(runs,version,model,materials,versions=[],now=Date.now()){
 const lineage=new Map([...runs.map(r=>r.version),...versions].filter(x=>x&&x.project_id===version.project_id).map(x=>[x.id,x]));
 const seen=new Set(),dirty=new Set(),visited=new Set(),matches=[];
 let id=version.parent_id;
 while(id&&lineage.has(id)&&!visited.has(id)&&visited.size<20){
  visited.add(id);
  const v=lineage.get(id);
  for(const k of Object.keys(version.content))if(v.content[k]!==version.content[k])dirty.add(k);
  const run=runs.find(r=>r.version_id===id&&r.version.project_id===version.project_id&&r.model===model);
  if(run){
   if(run.flowVersion!==flowVersion)break;
   const groups=arbitrate(run.steps.flatMap(s=>s.findings),run.decisions,run.ratings);
   for(const g of groups){
    const d=g.decision;
    if(!d||!d.updated)continue;
    const key=g.field+'|'+g.title;
    if(seen.has(key))continue;
    seen.add(key);
    const age=now-Date.parse(d.updated);
    if(!Number.isFinite(age)||age<0||age>90*86400000||d.action==='reset')continue;
    const roles=g.contributors;
    const relevant=[g.field,...roles.flatMap(r=>depends[r]||[])];
    if(relevant.some(k=>dirty.has(k))||roles.some(r=>[...dirty].some(k=>affects(r,k,v.content[k],version.content[k]))))continue;
    if(roles.some(k=>signature(run.materials||[],k)!==signature(materials,k)))continue;
    const retry=g.proposals.some(unsupported)||g.conflict||['reject','evidence','defer'].includes(d.action);
    matches.push({number:v.number,title:g.title,action:d.action,roles,retry});
    if(matches.length===12)return matches;
   }
  }
  id=v.parent_id;
 }
 return matches;
}
export function planReview(runs,version,model,materials,{full=false,tools=false,versions=[]}={}){
 const prev=version.parent_id&&runs.find(r=>r.version_id===version.parent_id&&r.version.project_id===version.project_id&&r.model===model&&r.flowVersion===flowVersion);
 const base=prev?.version.number||null;
 const memory=recall(runs,version,model,materials,versions);
 const revisit=new Set(memory.filter(m=>m.retry).flatMap(m=>m.roles));
 if(prev?.arbitration===1){
  for(const issue of arbitrate(prev.steps.flatMap(s=>s.findings),prev.decisions,prev.ratings)){
   if(issue.conflict||['reject','evidence','defer'].includes(issue.decision?.action)){
    for(const role of issue.contributors)revisit.add(role);
   }
  }
 }
 const changed=prev?Object.keys(version.content).filter(k=>version.content[k]!==prev.version.content[k]):[];
 const steps=Object.keys(depends).map(dimension=>{
  const old=prev?.steps.find(s=>s.dimension===dimension);
  const useTools=Boolean(tools&&model==='DeepSeek'&&only(materials,dimension).some(x=>x.shared));
  const touched=changed.filter(k=>affects(dimension,k,prev.version.content[k],version.content[k])||old?.findings.some(f=>f.field===k||f.evidence.some(e=>e.source_id==='plan:'+k)));
  let reason=full?'完整审查':!prev?'没有同模型的可复用父版本':old?.status!=='completed'?'上次未完成':old.findings.some(f=>f.judgment==='insufficient'&&prev.version.content[f.field]?.trim())?'上次证据不足':revisit.has(dimension)?'存在分歧或意见未获采纳':touched.length?'相关方案字段变化':
   useTools!==old.useTools?'取证方式变化':signature(prev.materials||[],dimension)!==signature(materials,dimension)?'证据或授权变化':'';
  const reuse=!reason;
  return {dimension,useTools,touched,reason:reason||'相关字段和证据未变',reused:reuse?base:null,
   findings:reuse?structuredClone(old.findings):[],status:reuse?'completed':'queued',attempts:0,error:null,events:[]};
 });
 const planned=steps.filter(x=>!x.reused);
 const min=model==='DeepSeek'?planned.length:0;
 return {flowVersion,base,changed,steps,memory,min,max:min+planned.filter(x=>x.useTools).length};
}
const label={method:'方法与归因',data:'数据划分',metrics:'评价指标',repro:'可复现性'};
export function traceText(run){
 if(!run.flowVersion)return [];
 return ['','## 执行追踪','',...(run.memory||[]).map(m=>'- v'+m.number+' · '+m.title+' · '+(m.retry?'触发复查':'仅提示')),...run.steps.flatMap(s=>[
  '- '+(label[s.dimension]||s.dimension)+' · '+s.reason+(s.reused?' · 沿用 v'+s.reused:'')+' · '+s.findings.length+' 项发现',
  ...s.events.flatMap(e=>['  - 第 '+e.attempt+' 次 · '+e.outcome+' · '+(e.elapsed??'—')+' ms',
   ...e.calls.map(c=>'    - '+c.request_id+' · '+c.status+' · '+c.elapsed+' ms · Token 输入 '+(c.input??'—')+' / 输出 '+(c.output??'—')+
     c.tools.map(t=>' · '+t.name+' → '+(t.sources.join(', ')||'未命中')).join(''))])
 ])];
}
