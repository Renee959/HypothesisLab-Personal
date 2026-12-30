import {traceText} from "./planner.js";
import {reviewWithModel,ruleModel} from "./browser-models.js?v=web3";

export const fields = {
  question:"研究问题",hypothesis:"研究假设",task_type:"任务类型",dataset:"数据来源",split:"数据划分",
  comparison:"基线与实验组",controls:"控制条件",metrics:"评价指标",training:"运行设置",constraints:"资源约束",
};
export const required = ["question","hypothesis","task_type","dataset","comparison","metrics"];
export const dimensions = {
  method:"方法与归因",data:"数据划分",metrics:"评价指标",repro:"可复现性",
};
const checks = {
  method:["controls","控制条件待补充","列出两组保持一致的实验设置。"],
  data:["split","数据划分待补充","写清参考库、验证集和测试集，并核查跨分区重复。"],
  metrics:["metrics","评价指标待补充","声明主指标、统计单位及类别汇总口径。"],
  repro:["training","运行设置待补充","记录运行版本、随机种子及失败计分口径。"],
};
export const isMissing=value=>!value?.trim() || /^(待定|无|未填写|待补充|暂无|不详|n\/a)$/i.test(value.trim());
export const preflight=content=>{
  const blocked=required.filter(field=>isMissing(content[field]));
  const warnings=Object.keys(fields).filter(field=>!required.includes(field) && isMissing(content[field]));
  return {ready:!blocked.length,blocked,warnings};
};
const severityOrder=["critical","high","medium","low"];

function copyFinding(raw,dimension,sources) {
  if (!raw || typeof raw!=="object" || !Object.hasOwn(fields,raw.field) || typeof raw.title!=="string" || !raw.title.trim()) return null;
  const evidence=(Array.isArray(raw.evidence)?raw.evidence:[]).slice(0,4).flatMap(ref=>{
    const source=sources.find(item=>item.source_id===ref?.source_id);
    const quote=typeof ref?.quote==="string"?ref.quote.trim().slice(0,240):"";
    if (!source || !quote || !source.text.includes(quote)) return [];
    const {text,issue,hits,detail,...metadata}=source;
    return [{...metadata,quote}];
  });
  const text=(value,limit)=>typeof value==="string"?value.trim().slice(0,limit):"";
  const verified=evidence.length && (raw.judgment!=="confirmed" || evidence.some(ref=>ref.kind==="plan"));
  return {
    dimension,id:crypto.randomUUID(),field:raw.field,title:text(raw.title,140),
    severity:severityOrder.includes(raw.severity)?raw.severity:"medium",
    judgment:verified && ["confirmed","potential"].includes(raw.judgment)?raw.judgment:"insufficient",
    rationale:text(raw.rationale,900),recommendation:text(raw.recommendation,900),
    verification:text(raw.verification,900),
    replacement:verified?text(raw.replacement,raw.field==="task_type"?120:raw.field==="comparison"?3000:2000):"",
    evidence,
  };
}

const additionalChecks=[
  ["data", ["split", "controls", "training"], "split", "(?:测试集|测试数据|测试样本)(?:上|中|的|来|用于|参与|进行|反复|直接|宏\\s*F1|得分|表现|结果|准确率|\\s){0,6}(?:调参|调优|优化阈值|(?:选择|挑选|筛选)(?:最优|最佳|模型|阈值|参数|超参|C\\b|\\s*C\\b|学习率)|确定阈值|拟合(?:标准化|归一化|预处理))", "测试数据可能参与选参或拟合", "用训练集拟合预处理器，在验证集选参，锁定测试集。", "核对拟合、选参及最终评估的样本编号。"],
  ["method", ["comparison"], "confounding", "同时(?:更换|改变|调整|修改)[^。；\\n]{0,28}(?:和|与|及|、)[^。；\\n]{1,45}|(?:新增|额外加入|增加|添加)[^。；\\n]{1,22}(?:同时|且|还将)[^。；\\n]{0,14}(?:扩增|模型|训练轮数|学习率|优化器)", "多项条件同时改变，需核对归因范围", "若要判断单个因素的贡献，增加单因素对照。", "检查两组配置差异和实验目标。"],
  ["metrics", ["metrics"], "metric", "(?:仅用|只用|仅以|只以|唯一(?:的)?评价(?:量|指标)(?:是|为))[^。；\\n]{0,12}(?:耗时|时延|延迟|内存占用|吞吐量|算力|运行时间)", "资源指标无法单独验证预测质量", "增加直接对应研究目标的质量指标，资源消耗单独汇报。", "对照研究假设与实际计分字段。"],
  ["repro", ["training"], "config", "(?:环境|依赖|配置|参数|版本|种子)[^。；\\n，]{0,12}(?:未留档|无记录|未保存|未记录|丢失|无法还原)|(?:删除|未保存|不保留|未保留)(?:全部|所有|运行|训练|环境|模型|实验|的){0,4}(?:配置|参数|依赖|版本|种子)", "运行配置缺乏可追溯记录", "归档完整配置、依赖版本与随机状态。", "在独立环境中复核运行记录。"],
  ["method", ["comparison"], "baseline", "(?:基线|对照组?)[^。；\\n]{1,52}(?:实验组|处理组)[^。；\\n]{1,52}", "基线模型与输入特征同时改变", "固定模型和训练条件，单独比较特征变化。", "核对两组模型类型与输入字段。"]
];
function modelSwap(text){
 const pair=text.split(/实验组|处理组/);
 const family=/逻辑回归|随机森林|线性回归|决策树|支持向量机|神经网络|XGBoost|SVM|BERT|ResNet/gi;
 const names=pair.map(x=>x.match(family)?.map(v=>v.toLowerCase())||[]);
 return names.length===2&&names.every(x=>x.length===1)&&names[0][0]!==names[1][0]&&/(?:增加|新增|加入|额外|、|特征)/.test(pair[1]);
}
// Check the local clause, not unrelated negations elsewhere in the paragraph.
function activeClaim(text,match){
 const prefix=text.slice(0,match.index).split(/[。；！？\n，,]/).pop().trim();
 const tail=text.slice(match.index+match[0].length).split(/[。；！？\n，,]/)[0];
 if(/(?:禁止|避免|不应|不要|不得|不能|不再|请勿|严禁|不可|并非|没有|并不|排除|过滤掉|剔除|不采用|不允许|杜绝|防止|从未|不使用|拒绝)(?:了|将|所有|任何|出现|的做法|在|用|对|使用|把|将会|直接|再|“|「|\s)*$/.test(prefix))return false;
 if(/^(?:的)?(?:运行|样本|做法|情况)?(?:均|已|全部|均已|一律)?(?:排除|禁止|剔除|作废|不纳入|不允许)/.test(tail))return false;
 return !(/(?:过去|旧版|原方案|此前|早期|曾经)/.test(prefix)&&/(?:现在|现已|此次|当前|改为|本次)/.test(text.slice(match.index)));
}
export async function checkDimension(run,dimension,docs,opts={}) {
  const [field,title,recommendation]=checks[dimension];
  const source=Object.entries(run.version.content)
    .filter(([,value])=>value)
    .map(([key,text])=>({source_id:"plan:"+key,kind:"plan",field:key,name:fields[key],locator:"方案字段",text:text}));
  source.push(...docs);
  const rule=isMissing(run.version.content[field])?{
    field,title,recommendation,severity:"medium",judgment:"insufficient",
    rationale:"当前方案缺少该字段的具体内容。",verification:"补齐字段后重新检查。",evidence:[],
  }:null;
  const findings=run.model===ruleModel?[]:await reviewWithModel(run.model,dimensions[dimension],source,opts);
  const flags=[];
  const add=(field,title,pattern,recommendation,verification)=>{
    const ref=source.find(s=>s.field===field);
    if(!ref)return;
    const match=[...ref.text.matchAll(new RegExp(pattern,'g'))].find(m=>activeClaim(ref.text,m));
    const quote=match?.[0],start=match?Math.max(0,match.index-60):0;
    if (quote) flags.push({field,title,recommendation,verification,severity:dimension==="repro"?"medium":"high",judgment:"potential",
      rationale:"请核对方案中的这段表述是否会影响结论。",evidence:[{source_id:ref.source_id,quote:ref.text.slice(start,start+240)}]});
  };
  if(run.model===ruleModel) {
    for(const [role,fieldsToCheck,category,pattern,label,advice,verify] of additionalChecks){
      if(role!==dimension)continue;
      const plan=run.version.content;
      if(category==='metric'&&!/(分类|预测质量|准确率|召回率|宏平均|F1|精度|误差)/i.test([plan.question,plan.hypothesis,plan.metrics].join(' ')))continue;
      if(category==='metric'&&/(?:降低|缩短|减少|优化|比较|改善).{0,10}(?:耗时|时延|延迟|内存|算力|运行时间)/.test(plan.question))continue;
      if(category==='baseline'&&!modelSwap(plan.comparison||''))continue;
      if(role==='method'&&/(?:仅比较整体|不归因|不作单因素|不分析单项)/.test(plan.comparison))continue;
      for(const key of fieldsToCheck) add(key,label,new RegExp(pattern),advice,verify);
    }
    if(dimension==="data") add("split","检查预处理是否使用了测试数据",/先(?:在|对|用)?(?:全量|全部|完整)数据.{0,14}(?:归一化|标准化).{0,10}(?:再|后).{0,6}(?:划分|切分)/,
      "先划分数据，在训练集上拟合预处理参数。","核查拟合时使用的样本编号。");
    if(dimension==="method" && /(?:单轮|一轮|1轮)/.test(run.version.content.comparison) && /(?:多轮|三轮|3轮)/.test(run.version.content.comparison)) add("comparison","索引和诊断轮数可能同时变化",/(?:单轮|一轮|1轮).{0,60}索引.{0,50}(?:多轮|三轮|3轮)|索引.{0,20}(?:单轮|一轮|1轮).{0,60}索引.{0,20}(?:多轮|三轮|3轮)/,
      "固定诊断轮数，再单独比较两种索引。","在相同轮数下比较主指标。");
    if(dimension==="metrics") add("metrics","仅报告最优结果可能高估效果",/(?:只|仅)(?:报告|保留|记录|取).{0,8}(?:最高|最佳|最好|最优)/,
      "预先确定汇总方式，报告多次运行的分布。","逐次复核全部运行记录。");
    if(dimension==="repro") add("training","随机种子未固定或未记录",/(?:不固定|不记录|未记录|未固定)(?:随机)?种子/,
      "保存各次运行的种子及环境版本。","用相同配置复跑一次。");
  }
  return [rule,...flags,...findings].map(row=>copyFinding(row,dimension,source)).filter(Boolean);
}

import {arbitrate,evidenceLabels} from './arbitration.js';
export function issuesFor(run) {
  const groups=new Map();
  for(const item of run.materials??[]){
   if(item.kind!=='tool'||!item.issue)continue;
   const risk={...item.issue,origin:'calculation',id:'tool-'+run.id,dimension:item.roles[0],judgment:'potential',
    rationale:item.text,replacement:'',evidence:[{source_id:item.source_id,kind:item.kind,name:item.name,locator:item.locator,quote:item.text}]};
   groups.set('tool-'+item.source_id,[risk]);
  }
  for (const step of run.steps) {
    for (const proposal of step.findings) {
      const title=proposal.title.toLowerCase().replace(/[\s，。！？,.!?]/g,"");
      const id=`${proposal.field}:${title}`;
      if (!groups.has(id)) groups.set(id,[]);
      groups.get(id).push(proposal);
    }
  }
  // Historical saved decisions use the old field/title keys. Keep them addressable.
  if(run.arbitration===1)return arbitrate([...groups.values()].flat(),run.decisions,run.ratings);
  return Array.from(groups,([id,proposals])=>{
    proposals.sort((a,b)=>severityOrder.indexOf(a.severity)-severityOrder.indexOf(b.severity));
    const decision=Object.hasOwn(run.decisions,id)?run.decisions[id]:null;
    return {...proposals[0],id,proposals,decision,conflict:new Set(proposals.map(x=>x.judgment)).size>1};
  }).sort((a,b)=>severityOrder.indexOf(a.severity)-severityOrder.indexOf(b.severity));
}

export function reportText(run,revisions,feedback) {
  const stateLabels={completed:"已完成",failed:"失败",queued:"排队中",running:"运行中"};
  const labels={accept:"已采纳",edit:"修改后采纳",reject:"已驳回",evidence:"待补证",defer:"已暂缓",resolve:"已处理",reset:"待处理"};
  return [
    "# HypothesisLab 实验审计报告","",`- 方案版本 v${run.version.number}`,`- 审查方式 ${run.model}`,`- 记录时间 ${run.created}`,
    "","## 视角完成情况","",...run.steps.map(step=>`- ${dimensions[step.dimension]} · ${stateLabels[step.status]}${step.error?" · "+step.error:""}`),
    "","## 方案快照","",...Object.entries(fields).map(([field,label])=>`- **${label}** ${run.version.content[field] || "待补充"}`),
    ...traceText(run),
    "","## 检索与工具记录","",...(run.materials?.length?run.materials.map(x=>'- '+x.name+' / '+x.locator+' · '+x.roles.map(k=>dimensions[k]).join('、')+' · '+(x.shared?'允许发送':'仅本地')+'\n  - '+x.text+(x.detail?'\n  - '+x.detail:'')):['未检索到相关片段或未选择表格。']),
    "","## 审查发现","",...issuesFor(run).flatMap(issue=>[
      `### ${issue.title}`,...(issue.reason?[`- ${issue.proposals.length} 条意见 · ${dimensions[issue.primary]} · ${issue.reason}`]:[]),`- 人工决定 ${labels[issue.decision?.action??"reset"]}`,
      ...[issue.decision?.note,issue.decision?.replacement].filter(Boolean).map(text=>`- ${text}`),
      ...issue.proposals.flatMap(proposal=>[`- ${dimensions[proposal.dimension]} · ${proposal.title}（${proposal.severity}） · 引文${evidenceLabels[proposal.rating]||"尚未复核"} · ${proposal.rationale}`,
        ...proposal.evidence.map(ref=>`  - ${ref.name} / ${ref.locator}「${ref.quote}」${ref.url?` <${ref.url}>`:""}`),
        `  - 建议 ${proposal.recommendation}`,`  - 验证 ${proposal.verification}`]),"",
    ]),
    "## 修订版本","",...revisions.flatMap(version=>[`- v${version.number}`,...version.changes.map(change=>`  - ${fields[change.field]} · 修改前 ${change.before} · 修改后 ${change.after}`)]),
    "","## 实验结果反馈","",...feedback.map(({number,data})=>`- v${number} · ${data.metric} · 实测 ${data.observed}${data.expected?" · 预期 "+data.expected:""} · ${({supports:"支持",contradicts:"反驳",inconclusive:"暂不确定"})[data.outcome]??"暂不确定"}${data.issue_title?" · 关联风险 "+data.issue_title:""} · ${data.note}`),
  ].join("\n")+"\n";
}
