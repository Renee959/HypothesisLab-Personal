import {arbitrate} from './arbitration.js';
const depends={
 method:['question','hypothesis','task_type','comparison','controls','dataset','split','training','metrics'],
 data:['question','task_type','dataset','split','controls','comparison'],
 metrics:['question','hypothesis','task_type','metrics','comparison','dataset','split'],
 repro:['question','task_type','dataset','split','training','constraints','controls','comparison']
};
export const flowVersion='review-2';
export function markSharing(items,allowed,model){
 return items.map(x=>({...x,shared:model==='DeepSeek'&&Boolean(allowed?.some(y=>y.source_id===x.source_id&&y.text===x.text&&y.roles.join()===x.roles.join()))}));
}
const only=(items,key)=>items.filter(x=>x.roles.includes(key));
const signature=(items,key)=>JSON.stringify(only(items,key).map(x=>[x.source_id,x.document_id,x.name,x.locator,x.text,x.detail,!!x.shared]));
export function planReview(runs,version,model,materials,{full=false,tools=false}={}){
 const prev=version.parent_id&&runs.find(r=>r.version_id===version.parent_id&&r.version.project_id===version.project_id&&r.model===model&&r.flowVersion===flowVersion);
 const base=prev?.version.number||null;
 const revisit=new Set();
 if(prev?.arbitration===1){
  for(const issue of arbitrate(prev.steps.flatMap(s=>s.findings),prev.decisions)){
   if(issue.conflict||['reject','evidence','defer'].includes(issue.decision?.action)){
    for(const role of issue.contributors)revisit.add(role);
   }
  }
 }
 const changed=prev?Object.keys(version.content).filter(k=>version.content[k]!==prev.version.content[k]):[];
 const steps=Object.entries(depends).map(([dimension,keys])=>{
  const old=prev?.steps.find(s=>s.dimension===dimension);
  const useTools=Boolean(tools&&model==='DeepSeek'&&only(materials,dimension).some(x=>x.shared));
  const touched=changed.filter(k=>keys.includes(k)||old?.findings.some(f=>f.field===k||f.evidence.some(e=>e.source_id==='plan:'+k)));
  let reason=full?'完整审查':!prev?'没有同模型的可复用父版本':old?.status!=='completed'?'上次未完成':revisit.has(dimension)?'存在分歧或意见未获采纳':touched.length?'相关方案字段变化':
   useTools!==old.useTools?'取证方式变化':signature(prev.materials||[],dimension)!==signature(materials,dimension)?'证据或授权变化':'';
  const reuse=!reason;
  return {dimension,useTools,touched,reason:reason||'相关字段和证据未变',reused:reuse?base:null,
   findings:reuse?structuredClone(old.findings):[],status:reuse?'completed':'queued',attempts:0,error:null,events:[]};
 });
 const planned=steps.filter(x=>!x.reused);
 const min=model==='DeepSeek'?planned.length:0;
 return {flowVersion,base,changed,steps,min,max:min+planned.filter(x=>x.useTools).length};
}
const label={method:'方法与归因',data:'数据划分',metrics:'评价指标',repro:'可复现性'};
export function traceText(run){
 if(!run.flowVersion)return [];
 return ['','## 执行追踪','',...run.steps.flatMap(s=>[
  '- '+(label[s.dimension]||s.dimension)+' · '+s.reason+(s.reused?' · 沿用 v'+s.reused:'')+' · '+s.findings.length+' 项发现',
  ...s.events.flatMap(e=>['  - 第 '+e.attempt+' 次 · '+e.outcome+' · '+(e.elapsed??'—')+' ms',
   ...e.calls.map(c=>'    - '+c.request_id+' · '+c.status+' · '+c.elapsed+' ms · Token 输入 '+(c.input??'—')+' / 输出 '+(c.output??'—')+
     c.tools.map(t=>' · '+t.name+' → '+(t.sources.join(', ')||'未命中')).join(''))])
 ])];
}
