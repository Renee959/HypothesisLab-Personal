// Work only on validated review findings, never on evaluation labels.
const categories=[
 ['selection','metrics',/选择性(?:报告|汇报|呈现)|择优(?:报告|汇报)|(?:只|仅|单独)(?:报告|记录|保留|取|汇报|展示|呈现).{0,22}(?:最高|最好|最佳|最优|最大值)|挑选最佳/],
 ['uncertainty','metrics',/置信区间|不确定性|方差|标准差/],
 ['target','metrics',/指标.{0,10}(?:偏离|不匹配|不一致)|目标.{0,10}(?:偏离|不匹配|不一致)/],
 ['overlap','data',/跨(?:集|分区).{0,8}(?:重复|重叠)|训练集.{0,10}测试集.{0,12}(?:重复|重叠|交叉)|样本重叠/],
 ['preprocessing','data',/(?:预处理|标准化|归一化).{0,18}(?:泄漏|泄露|划分)|全量.{0,16}(?:标准化|归一化)/],
 ['tuning','data',/测试集.{0,12}(?:调参|选参|选择超参数)/],
 ['confound','method',/混杂|控制变量|多个变量|同时(?:改变|变更|变化)/],
 ['seed','repro',/随机种子|随机性未/],
 ['version','repro',/依赖版本|环境版本|软件版本/]
];
const weight={critical:4,high:3,medium:2,low:1};
const norm=x=>String(x||'').toLowerCase().replace(/[\s，。！？,.!？?：:]/gu,'');
const refs=p=>p.evidence||[];
const direct=p=>refs(p).filter(e=>e.source_id==='plan:'+p.field||e.source_id?.startsWith('tool:'));
function describe(p){
 const title=norm(p.title);
 const category=categories.find(([, ,pattern])=>pattern.test(title));
 return {p,title,category,anchors:direct(p).map(e=>[e.source_id,norm(e.quote)])};
}
function equivalent(a,b){
 if(a.p.field!==b.p.field)return false;
 if(a.title===b.title&&(!a.anchors.length||!b.anchors.length)){
  // Missing evidence can be a dissenting judgment. Do not fuse different document excerpts.
  const left=refs(a.p),right=refs(b.p);
  return !left.length||!right.length||left.some(e=>right.some(f=>e.source_id===f.source_id&&e.quote===f.quote));
 }
 if(a.title!==b.title&&(!a.category||a.category[0]!==b.category?.[0]))return false;
 return a.anchors.some(([id,q])=>b.anchors.some(([other,r])=>id===other&&q&&r&&
   (q===r||(Math.min(q.length,r.length)>=6&&(q.includes(r)||r.includes(q))))));
}
const tool=p=>p.origin==='calculation';
const evidenceRank=p=>tool(p)?3:direct(p).length?2:refs(p).length?1:0;
const compare=(a,b)=>a<b?-1:a>b?1:0;
function conflicts(proposals){
 const reasons=[];
 if(new Set(proposals.map(x=>x.judgment)).size>1)reasons.push('判断类型不同');
 if(new Set(proposals.map(x=>x.severity)).size>1)reasons.push('风险等级不同');
 if(new Set(proposals.map(x=>x.replacement?.trim()).filter(Boolean)).size>1)reasons.push('改写方案不一致');
 const negative=x=>/无需|不存在|没有(?:发现|证据|风险)|未发现|已排除|不应|不建议|未发生/.test(x.title);
 if(new Set(proposals.map(negative)).size>1)reasons.push('结论方向不同');
 const advice=proposals.map(p=>p.recommendation||'');
 for(const verb of ['保留','删除','合并','采用','使用','固定','报告']){
  const no=new RegExp('(?:不要|不得|不应|不建议|无需|不可|禁止|避免)'+verb);
  if(advice.some(x=>no.test(x))&&advice.some(x=>!no.test(x)&&x.includes(verb))){
   reasons.push('建议方向不同');break;
  }
 }
 return reasons;
}
export const evidenceLabels={reset:'尚未复核',supports:'支持',partial:'部分支持',unrelated:'无关',contradicts:'矛盾'};
export const unsupported=p=>['unrelated','contradicts'].includes(p.rating);
const reviewed=p=>({supports:3,partial:2,unrelated:-1,contradicts:-2})[p.rating]||0;
export function arbitrate(findings,decisions={},ratings={}){
 findings=findings.map(p=>({...p,rating:ratings[p.id]||'reset'}));
 // Complete linkage prevents a long quote from bridging unrelated shorter excerpts.
 const ordered=findings.map(describe).sort((a,b)=>compare(a.title,b.title)||compare(a.p.dimension,b.p.dimension)||compare(a.p.id,b.p.id));
 const groups=[];
 for(const entry of ordered){
  const group=groups.find(g=>g.every(x=>equivalent(entry,x)));
  if(group)group.push(entry);else groups.push([entry]);
 }
 return groups.map(group=>{
  const owner=group[0].category?.[1];
  const proposals=group.map(x=>x.p).sort((a,b)=>reviewed(b)-reviewed(a)||evidenceRank(b)-evidenceRank(a)||
   Number(b.dimension===owner)-Number(a.dimension===owner)||weight[b.severity]-weight[a.severity]||
   compare(a.dimension,b.dimension)||compare(a.title,b.title)||compare(a.id,b.id));
  const first=proposals[0],reasons=conflicts(proposals);
  if(proposals.some(unsupported))reasons.push('有引文不支持判断');
  const id='risk-'+proposals.map(p=>p.id).sort().join('.');
  const decision=decisions[id]||null;
  const chosen=decision&&['accept','edit','resolve'].includes(decision.action)&&proposals.find(p=>p.id===decision.proposal_id);
  const lead=chosen||first;
  const reason=chosen?'人工已选择处理意见':reasons.length?reasons.join('、')+'，需人工复核':
   first.rating==='supports'?'优先展示经人工核对为支持的意见':tool(first)?'优先展示本地计算结果':owner===first.dimension&&direct(first).length?'优先展示引用直接依据的主责视角':'按直接依据和风险等级排序';
  return {...lead,id,decision,proposals,reason,conflict:!!reasons.length,primary:lead.dimension,
   contributors:[...new Set(proposals.map(p=>p.dimension))]};
 }).sort((a,b)=>weight[b.severity]-weight[a.severity]||compare(a.title,b.title));
}
export function summarize(findings){
 const groups=arbitrate(findings);
 return {raw:findings.length,count:groups.length,conflicts:groups.filter(x=>x.conflict).length,
  groups:groups.map(({title,primary,contributors,reason,conflict,proposals})=>({title,primary,contributors,reason,conflict,size:proposals.length}))};
}
