import {summarize} from './arbitration.js';
import {documentSearch} from './evidence.js';
import {planReview,flowVersion} from './planner.js';
import {dimensions,checkDimension} from './browser-review.js?v=web3';
import {reviewWithModel,ruleModel,keyGeneration} from './browser-models.js?v=web3';

export const suite='HL-Eval/1.0',roles=Object.keys(dimensions);
const base={
 question:'在相同计算预算下，增加特征能否改善工单紧急程度分类？',
 hypothesis:'引入工单标题特征后，测试集宏平均 F1 提高。',
 task_type:'三分类',dataset:'模拟工单 3000 条，三个类别各 1000 条，每个客户一条。',
 split:'按客户分层划分训练、验证和测试集 7:1:2。标准化参数仅用训练集拟合，测试集锁定。',
 comparison:'基线为正文逻辑回归，实验组只增加标题特征。',
 controls:'两组固定划分、训练预算与调参范围，验证集选参。',
 metrics:'按工单计算宏平均 F1，报告五次配对差值均值及 95% 置信区间。',
 training:'Python 3.12、sklearn 1.5，liblinear，C=1，最大迭代 500 次，记录随机种子 1 至 5。',
 constraints:'每组最多 10 分钟 CPU 时间。'
};
const leaks='先在全量数据上标准化，再划分训练、验证与测试集。';
const best='五次运行只报告最高宏平均 F1。';
const random='Python 3.12、sklearn 1.5，随机划分，未记录随机种子。';
const examples=[
 ['完整对照',{},[]],
 ['全量预处理',{split:leaks},['data']],
 ['选择性汇报',{metrics:best},['metrics']],
 ['随机性不可追溯',{training:random},['repro']],
 ['缺少控制条件',{controls:''},['method']],
 ['复合风险',{training:random,metrics:best,split:leaks},['data','metrics','repro']],
 ['测试集调参',{split:'划分后在测试集上反复挑选 C，再用同一测试集报告效果。'},['data']],
 ['基线同时变化',{comparison:'基线用正文逻辑回归，实验组用正文、标题和随机森林。'},['method']],
 ['目标口径偏离',{metrics:'只用训练耗时评价分类质量。'},['metrics']],
 ['环境未留档',{training:'运行环境及依赖均未留档，训练配置无法还原。'},['repro']],
 ['否定语境',{training:base.training+' 已排除未记录随机种子的运行。'},[]],
 ['仅变更资源预算',{constraints:'每组最多 12 分钟 CPU 时间。'},[]]
];
export const cases=examples.map(([title,patch,gold],i)=>({id:'E'+String(i+1).padStart(2,'0'),title,plan:{...base,...patch},gold}));
const docs=[
 ['method','对照设计应固定干扰因素。实验组仅增加标题特征，两组逻辑回归调参范围相同。'],
 ['data','训练、验证和测试集必须按客户隔离。标准化只可在训练集拟合，再用于其他分区。'],
 ['metrics','按工单统计宏平均 F1，报告多次配对差值均值和置信区间，避免只报告最高分。'],
 ['repro','运行记录包括 Python、sklearn 版本、逻辑回归求解器与随机种子。'],
 ['budget','计算预算由项目管理员核定。每组训练时间按分钟结算。'],
 ['format','工单标题和正文采用统一编码，附件图片采用独立编号。']
].map(([id,text])=>({id,name:id+'.md',kind:'md',chunks:[{id,text,locator:'§1'}]}));
export const modes={fixed:'固定四视角',dynamic:'动态复审',joint:'联合审查'};
const ratio=(n,d)=>d?n/d:null;
export function score(rows){
 let tp=0,fp=0,fn=0,tn=0,hits=0,rr=0,queries=0,failed=0,verified=0,cited=0,choices=0,hitsTool=0,valid=0,attempts=0,requests=0,tokens=0,known=true;
 for(const r of rows){
  for(const p of r.ranks){queries++;if(p){hits++;rr+=1/p}}
  for(const k of roles){
   if(r.failed.includes(k)){failed++;continue}
   if(r.pred.includes(k)){if(r.gold.includes(k))tp++;else fp++}
   else if(r.gold.includes(k))fn++;else tn++;
  }
  if(r.tools){choices++;if(r.calls.some(c=>c.tools.some(t=>t.name==='search_documents')))hitsTool++}
  for(const c of r.calls){
   requests++;if(c.input==null||c.output==null)known=false;else tokens+=c.input+c.output;
   verified+=c.verified||0;cited+=c.citations||0;
   valid+=c.tools.length;attempts+=c.tools.length+Number(!!c.invalidTool);
  }
 }
 return {tp,fp,fn,tn,failed,total:rows.length*4,precision:ratio(tp,tp+fp),recall:ratio(tp,tp+fn),
  f1:ratio(2*tp,2*tp+fp+fn),queries,hits,recall3:ratio(hits,queries),mrr:ratio(rr,queries),
  verified,cited,grounding:ratio(verified,cited),choices,hitsTool,selection:ratio(hitsTool,choices),
  attempts,valid,parameters:ratio(valid,attempts),requests,tokens:requests&&known?tokens:null};
}
function materials(plan){
 return documentSearch(plan,docs).map(x=>({...x,shared:true}));
}
function version(c){return {id:c.id,number:c===cases[0]?1:2,parent_id:c===cases[0]?null:'E01',project_id:suite,content:c.plan}}
function parentRun(row,model){
 return {arbitration:1,version:version(cases[0]),version_id:'E01',model,flowVersion,materials:materials(base),steps:roles.map(dimension=>({
  dimension,status:row.failed.includes(dimension)?'failed':'completed',useTools:false,findings:row.findings.filter(x=>x.dimension===dimension)
 }))};
}
export function prior(history,prompt){
 return history.find(h=>h.suite===suite&&h.flowVersion===flowVersion&&h.model==='DeepSeek'&&h.prompt===prompt&&h.mode==='fixed'&&h.rows[0]?.caseId==='E01'&&!h.rows[0].failed.length);
}
export function requiredCalls(history,prompt,id){
 const previous=prior(history,prompt),c=cases.find(x=>x.id===id);
 if(!previous||!c||c===cases[0])return 4;
 return planReview([parentRun(previous.rows[0],'DeepSeek')],version(c),'DeepSeek',materials(c.plan)).max;
}
export async function evaluate({mode='fixed',model=ruleModel,prompt='v4',id,history=[],tools=false}={}){
 const live=model==='DeepSeek',joint=mode==='joint',dynamic=mode==='dynamic',gen=keyGeneration();
 if(!Object.hasOwn(modes,mode)||(!live&&joint)||tools&&(!joint||!live)||live&&!cases.some(c=>c.id===id))throw Error('请选择有效的评测配置。');
 const previous=live&&dynamic?prior(history,prompt):null;
 if(live&&dynamic&&(!previous||id==='E01'))throw Error('动态复审需先用同版提示词完成 E01 固定四视角，再选 E02 至 E12。');
 const rows=[],start=performance.now();
 for(const c of live?[cases.find(x=>x.id===id)]:cases){
  const t=performance.now(),calls=[],failed=[],findings=[],errors=[],sources=materials(c.plan);
  const ranks=roles.map(k=>sources.filter(x=>x.roles.includes(k)).sort((a,b)=>b.hits.find(x=>x.role===k).score-a.hits.find(x=>x.role===k).score).findIndex(x=>x.document_id===k)+1);
  const parents=dynamic&&c!==cases[0]?[parentRun(previous?.rows[0]||rows[0],model)]:[];
  const {steps}=planReview(parents,version(c),model,sources,{full:!dynamic});
  let halt=false;
  for(const step of joint?[{dimension:'joint'}]:steps){
   const k=step.dimension;
   if(step.reused){findings.push(...step.findings);continue}
   if(halt||live&&gen!==keyGeneration()){failed.push(k);errors.push('本轮停止或密钥已更改');continue}
   try{
    const opts={calls,promptVersion:prompt,useTools:tools};
    if(joint){
     const plan=Object.entries(c.plan).map(([field,text])=>({kind:'plan',field,text}));
     findings.push(...await reviewWithModel(model,'联合审查',[...plan,...sources.slice(0,5)],opts));
    }else findings.push(...await checkDimension({model,version:version(c)},k,sources.filter(x=>x.roles.includes(k)),opts));
   }catch(e){
    if(!live)throw e;
    calls.push(...(e.trace||[]));errors.push(e.publicMessage||'请求或解析失败');halt=e.halt;
    failed.push(...(joint?roles:[k]));
   }
  }
  const pred=roles.filter(k=>findings.some(x=>x.dimension===k)),miss=c.gold.filter(k=>!pred.includes(k)&&!failed.includes(k)),extra=pred.filter(k=>!c.gold.includes(k));
  const arbitration=summarize(findings);
  const bad=!!arbitration.conflicts||!!(failed.length+miss.length+extra.length)||calls.some(x=>(x.verified||0)<(x.citations||0))||tools&&!calls.some(c=>c.tools.some(t=>t.name==='search_documents'));
  rows.push({caseId:c.id,title:c.title,gold:c.gold,pred,miss,extra,failed,bad,ranks,tools,calls,errors,findings,arbitration,
   reused:joint?[]:steps.filter(x=>x.reused).map(x=>x.dimension),ms:Math.round(performance.now()-t)});
 }
 return {id:crypto.randomUUID(),created:Date.now(),suite,flowVersion,mode,model,prompt:live?prompt:'rules',parent:previous?.id||null,
  ms:Math.round(performance.now()-start),rows,summary:score(rows)};
}
