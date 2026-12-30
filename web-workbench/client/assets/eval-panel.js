import {probe} from './probe-summary.js';
import {study} from './study-data.js';
import {evaluate,cases,suite,modes,requiredCalls,prior} from './evaluation.js';
import {paperDemo,hasKey,session,ruleModel,syncSession} from './browser-models.js?v=web3';
import {dimensions,fields} from './browser-review.js?v=web3';
import {snapshot,addEvaluation,annotate} from './browser-workspace.js?v=web3';

const pct=x=>x==null?'—':(100*x).toFixed(1)+'%';
const number=x=>Number.isFinite(x)?x:'—';
const fmt=t=>new Date(t).toLocaleString('zh-CN',{hour12:false});
const labels=arr=>arr.map(x=>Object.hasOwn(dimensions,x)?dimensions[x]:'未知').join('、')||'无';
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const $=id=>document.getElementById(id);
const history=()=>snapshot().evaluations;
let config={model:ruleModel,mode:'joint',prompt:'v4',id:'E03',tools:false};
let selected,onlyBad=false,working=false,message='';
const options=(items,key)=>items.map(([v,t])=>`<option value="${esc(v)}" ${key===v?'selected':''}>${esc(t)}</option>`).join('');
const current=()=>history().find(h=>h.id===selected)||history()[0];
const label=r=>[r.model,modes[r.mode],r.prompt,r.rows.length===1?r.rows[0].caseId:'全套',fmt(r.created)].join(' · ');
const cost=()=>config.mode==='dynamic'?requiredCalls(history(),config.prompt,config.id):config.mode==='joint'?(config.tools?2:1):4;
function detail(r){
 const c=cases.find(x=>x.id===r.caseId);
 return `<details class="ev-case"><summary><strong>${esc(r.caseId)}　${esc(r.title)}</strong>
 <span>${esc(labels(r.gold))}</span><span>${esc(labels(r.pred))}</span>
 <b class="${r.bad?'ev-warn':'ev-ok'}">${r.failed.length?'执行失败':r.miss.length&&r.extra.length?'误报及漏报':r.miss.length?'漏报':r.extra.length?'误报':r.arbitration?.conflicts?'意见分歧':r.bad?'取证异常':'一致'}${r.note?' · 已标注':''}</b></summary>
 <div class="ev-notes">
 ${r.errors.map(e=>`<p class="ev-warn">${esc(e)}</p>`).join('')}
 <p>耗时 ${number(r.ms)} ms　复用视角 ${esc(labels(r.reused))}　检索排名（方法 / 数据 / 指标 / 复现） ${esc(r.ranks.map(n=>n||'—').join(' / '))}</p>
 ${r.arbitration?`<p>${number(r.arbitration.raw)} 条原始意见 → ${number(r.arbitration.count)} 项风险 · ${number(r.arbitration.conflicts)} 项分歧</p>
 ${r.arbitration.groups.map(g=>`<p>${esc(g.title)} · ${number(g.size)} 条 · ${esc(labels(g.contributors))} · ${esc(g.reason)}</p>`).join('')}`:''}
 ${r.findings.map(f=>`<p><strong>${esc(labels([f.dimension]))} · ${esc(f.title)}</strong>　${esc(f.rationale)} ${(f.evidence||[]).map(e=>'「'+esc(e.quote)+'」').join(' ')}</p>`).join('')}
 ${r.calls.map(x=>`<p>${esc(x.status)} · ${number(x.elapsed)} ms · 输入 ${number(x.input)} / 输出 ${number(x.output)} Token　${x.tools.map(t=>esc(t.name)+' → '+esc(t.sources.join(', ')||'未命中')).join(' ')}</p>`).join('')}
 <details><summary>查看合成方案</summary>${Object.entries(c?.plan||{}).map(([k,v])=>`<p>${fields[k]}　${esc(v||'未填')}</p>`).join('')}</details>
 <label>复核备注<input maxlength="500" placeholder="记录误判原因或修复建议" data-note="${esc(r.caseId)}" value="${esc(r.note)}"></label>
 </div></details>`;
}
function results(r){
 const s=r.summary;
 const metrics=[['精确率',pct(s.precision)],['召回率',pct(s.recall)],['F1',pct(s.f1)],['完成判断',number(s.total-s.failed)+' / '+number(s.total)],['请求数',number(s.requests)],['Token',number(s.tokens)]];
 const all=r.rows.every(x=>x.arbitration);
 const sum=k=>r.rows.reduce((n,x)=>n+x.arbitration[k],0);
 const bad=r.rows.filter(x=>x.bad);
 const comparables=history().filter(x=>x.suite===r.suite&&x.rows.map(y=>y.caseId).join()===r.rows.map(y=>y.caseId).join());
 return `<section class="panel ev-result"><div class="panel-head"><h2>评测记录</h2><button class="btn mini" id="ev-export">导出 JSON</button></div>
 <div class="card-body">
 <select aria-label="历史记录" id="ev-history">${options(history().map(x=>[x.id,label(x)]),r.id)}</select>
 <div class="ev-metrics">${metrics.map(([title,v])=>`<div>${title}<b>${v}</b></div>`).join('')}</div>
 ${all?`<p>原始意见 ${number(sum('raw'))} 条　合并后 ${number(sum('count'))} 项　分歧 ${number(sum('conflicts'))} 项。下方按原始视角计分，合并不改变模型得分。</p>`:''}
 <p>命中 ${number(s.tp)}　误报 ${number(s.fp)}　漏报 ${number(s.fn)}　正确排除 ${number(s.tn)}　失败 ${number(s.failed)}　总耗时 ${number(r.ms)} ms</p>
 <p>文档召回@3　${pct(s.recall3)}（${number(s.hits)}/${number(s.queries)}）　MRR　${s.mrr==null?'—':Number(s.mrr).toFixed(3)}　引文核验 ${pct(s.grounding)}（${number(s.verified)}/${number(s.cited)}）</p>
 <p>检索工具选择 ${pct(s.selection)}（${number(s.hitsTool)}/${number(s.choices)}）　参数通过率 ${pct(s.parameters)}（${number(s.valid)}/${number(s.attempts)}）</p>
 <details><summary>同组样例对比 · ${comparables.length} 次记录</summary>
 ${comparables.map(x=>`<p>${esc(label(x))}　F1 ${pct(x.summary.f1)}　失败 ${number(x.summary.failed)}　复用 ${x.rows.reduce((n,y)=>n+y.reused.length,0)} 次　${number(x.ms)} ms　${number(x.summary.tokens)} Token</p>`).join('')}</details>
 </div></section>
 <section class="panel"><div class="panel-head"><h2>逐例复核</h2><button class="btn mini" id="ev-filter">${onlyBad?'查看全部':'仅看异常 · '+bad.length}</button></div>
 <div class="ev-head"><span>样例</span><span>预期风险</span><span>实际报告</span><span>判定</span></div>
 ${(onlyBad?bad:r.rows).map(detail).join('')||'<p class="card-body">本轮没有异常样例。</p>'}</section>`;
}
let sample='H47',partition='all',trial='mean';
const different=c=>c.gold.join()!==c.blind.join();
function studyPanel(){
 const list=study.cases.filter(c=>partition==='all'||partition===c.partition||(partition==='diff'&&different(c)));
 const c=list.find(x=>x.id===sample)||list[0];
 const subset=study.trials.filter(t=>trial==='mean'||String(t.trial)===trial);
 const table=[['joint','单次联合'],['fixed','固定四视角'],['dynamic','动态复审'],['parent','父版本准备']].map(([mode,name])=>{
  const rows=subset.filter(t=>t.mode===mode);
  const avg=k=>rows.some(t=>t[k]==null)?null:rows.reduce((a,b)=>a+b[k],0)/rows.length;
  const a=rows.map(t=>t.answers[c.id]).filter(Boolean).map(x=>Object.keys(x).length<4?'缺失':labels(Object.keys(dimensions).filter(k=>x[k])));
  return `<tr><th scope="row">${name}</th><td>${pct(avg('f1'))}</td><td>${Math.round(avg('tokens')).toLocaleString('en-US')}</td><td>${(avg('ms')/1000).toFixed(1)} s</td><td>${[...new Set(a)].join(' / ')||'—'}</td></tr>`;
 }).join('');
 return `<section class="panel ev-study"><div class="panel-head"><h2>跨任务评测集</h2><span>60 份合成方案 · 10 个任务</span></div>
 <div class="card-body">
 <p>按任务划分开发集和留出集。模型未见设计标签，盲审与设计标签有 ${study.cases.filter(different).length} 处分歧，保留原判供人工核查。</p>
 <div class="ev-form"><label>范围<select id="ev-partition">${options([['all','全部 60'],['diff','分歧 2'],['dev','开发 42'],['holdout','留出 18']],partition)}</select></label>
 <label>查看方案<select id="ev-sample">${options(list.map(x=>[x.id,x.id+' · '+x.task+(different(x)?' · 有分歧':'')]),c.id)}</select></label>
 <label>实测记录<select id="ev-trial">${options([['mean','三轮均值'],['1','第 1 轮'],['2','第 2 轮'],['3','第 3 轮']],trial)}</select></label></div>
 <h3>${esc(c.plan.question)}</h3>
 <dl>${Object.entries(c.plan).slice(1).map(([k,v])=>`<dt>${esc(fields[k]||k)}</dt><dd>${esc(v)}</dd>`).join('')}</dl>
 <p class="${different(c)?'ev-warn':'ev-ok'}" id="study-verdict">设计标签　${labels(c.gold)}　　模型盲审　${labels(c.blind)}　${different(c)?'待人工裁决':'一致'}</p>
 <h3>架构对比 · 15 份留出修订稿</h3>
 <p>每轮对同一批方案做四项风险判断，轮换执行顺序。表内 F1、用量与串行耗时按整批统计，末列显示所选样例的判断。父版本仅用于动态复审，单列准备成本。</p>
 <div class="study-scroll"><table><thead><tr><th>策略</th><th>F1</th><th>Token</th><th>耗时</th><th>${c.id} 命中视角</th></tr></thead><tbody>${table}</tbody></table></div>
 <p>${study.model} · 温度 ${study.temperature} · 只读回放，无需密钥。开发样例未参加架构对比，未参测项显示 —。</p>
 <p>本批任务的风险描述明确，三种策略得分相同。实验只测风险分类，未评估检索、引文和建议质量，不能推断真实科研任务的准确率。</p>
 </div></section>`;
}
function probePanel(){
 const rows=Object.entries(probe.runs).map(([version,{full:s,tokens}])=>`<tr><th scope="row">${version}</th><td>${s.correct}/${s.total}</td><td>${s.failed}</td><td>${s.fp}</td><td>${s.fn}</td><td>${pct(s.f1)}</td><td>${tokens.toLocaleString('en-US')}</td></tr>`).join('');
 const {v2,v4}=probe.paired;
 const compare=probe.runs.v4.cases.map((c,i)=>{
  const value=x=>labels(x.pred)+(x.failed.length?'（失败：'+labels(x.failed)+'）':'');
  return `<tr><th scope="row">${esc(c.id)}</th><td>${esc(labels(c.gold))}</td><td>${esc(value(probe.runs.v2.cases[i]))}</td><td>${esc(value(c))}</td></tr>`;
 }).join('');
 return `<section class="panel ev-study" id="probe-review"><div class="panel-head"><h2>四视角审查实测</h2><span>20 份合成方案 · 每版 80 项判断</span></div>
 <div class="card-body">
 <p>在 v2 和 v4 都完成的 ${v4.total} 项判断中，误报从 ${v2.fp} 项降至 ${v4.fp} 项，F1 从 ${pct(v2.f1)} 升至 ${pct(v4.f1)}。每条意见按原始视角计分，合并前就能看出重复报告。</p>
 <div class="study-scroll"><table><thead><tr><th>版本</th><th>答对 / 全部</th><th>失败</th><th>误报</th><th>漏报</th><th>完成项 F1</th><th>Token</th></tr></thead><tbody>${rows}</tbody></table></div>
 <p>同一模型和输入，每版各跑一次。v4 细分职责，简化回复，单次输出上限从 2,048 提高到 4,096。失败不算答对，误报、漏报和 F1 只统计完成项。合成样例用于调试，不代表真实科研场景的准确率。</p>
 <details><summary>查看 20 份方案的判定与两处分歧</summary>
 <p>X06 把没有说明划分种子推断成没有记录。X07 提到十次运行，运行设置只写了五个种子，原标签未标复现风险。两项均按原标签计为误报。</p>
 <div class="study-scroll"><table><thead><tr><th>编号</th><th>设计标签</th><th>v2</th><th>v4</th></tr></thead><tbody>${compare}</tbody></table></div></details>
 </div></section>`;
}
export function evaluationPanel(){
 const live=config.model==='DeepSeek',r=current();
 return `<div id="eval-center"><section class="panel">
 <div class="panel-head"><h2>实验审查评测</h2><span>${suite}　12 份合成方案</span></div>
 <div class="card-body">
 <p>同一份工单分类方案，逐项改变数据划分、实验组、指标或运行条件，检查审查员能否发现风险。评测不读取个人项目。</p>
 <fieldset class="ev-form" ${working?'disabled':''}>
 <label>评测方式<select id="ev-model">${options([[ruleModel,'规则回归 · 无费用'],...(paperDemo?[]:[['DeepSeek','DeepSeek · 个人密钥']])],config.model)}</select></label>
 ${live?`<label>策略<select id="ev-mode">${options(Object.entries(modes),config.mode)}</select></label>
 <label>提示词<select id="ev-prompt">${options([['v1','v1 基础审查'],['v2','v2 核对排除条件'],['v3','v3 主责与反证核查'],['v4','v4 分视角核查（默认）']],config.prompt)}</select></label>
 <label>样例<select id="ev-id">${options(cases.map(c=>[c.id,c.id+' '+c.title]),config.id)}</select></label>`:''}
 <button class="btn primary" id="ev-run">${working?'评测中…':live?'运行单例':'运行 12 例对比'}</button>
 </fieldset>
 ${live&&config.mode==='joint'?`<label><input type="checkbox" id="ev-tools" ${config.tools?'checked':''} ${working?'disabled':''}> 提供文档检索工具，检查模型是否主动取证</label>`:''}
 <p>${!live?'同时运行固定四视角与动态复审。初次版本完整审查，后续版本按字段和依据的变化决定是否复用。':
 (config.mode==='dynamic'?'先用同版提示词对 E01 进行固定审查，再选其余样例。复用的判断也参与评分。':'')+'本轮最多 '+cost()+' 次付费请求。'+(hasKey()?'':'请先登录并设置个人密钥。')}</p>
 <details><summary>判定口径与限制</summary><p>按方案和视角统计。一个视角报告至少一项风险即为阳性。失败单列，不计入精确率、召回率和 F1。无分母显示 —。合成标签由设计者指定，不能代表真实科研准确率。</p>
 <p>每个视角在六段合成资料中有一个目标来源。召回@3 与 MRR 衡量本地检索。引文核验只检查出处和连续原文。启用工具时统计主动检索的样例比例，以及通过参数校验的调用占比。未返回用量时不估算 Token。</p>
 <p>v1 要求核对方案并提供原文。v2 增加对排除条件的核查，要求单一主责视角，排除纯优化建议。v3 按问题根因划分主责，复核否定语境、历史修正和目标字段引文。v4 对四视角分别限定范围和排除条件，联合审查沿用综合提示词。动态复审的耗时和用量不包含父版本。</p></details>
 <p role="status" class="ev-warn">${esc(message)}</p>
 </div></section>${r?results(r):''}${probePanel()}${studyPanel()}</div>`;
}
function repaint(){if($('eval-center'))$('eval-center').outerHTML=evaluationPanel()}
async function start(){
 if(working)return;
 message='';
 const live=config.model==='DeepSeek';
 if(live&&!hasKey()){
  if(session?.authenticated)window.dispatchEvent(new Event('hl-key-open'));else $('account-open').click();
  return;
 }
 if(live&&config.mode==='dynamic'&&(!prior(history(),config.prompt)||config.id==='E01')){
  message='请先完成相同提示词的 E01 固定四视角审查，再选择其他样例。';repaint();return;
 }
 if(live&&!confirm('仅发送所选合成方案和合成材料，经本站后端使用你的个人密钥调用 DeepSeek，最多 '+cost()+' 次。确认付费运行？'))return;
 working=true;repaint();
 try{
  if(live){
   const user=await syncSession();
   if(cost()&&!user.remaining)throw Error('个人调用次数已用完。');
   if(user.remaining<cost()||user.cooldowns.length+cost()>4)throw Error('当前可用次数不足，请查看账户上限或稍后重试。');
  }
  for(const mode of live?[config.mode]:['fixed','dynamic']){
   const report=await evaluate({...config,mode,tools:live&&mode==='joint'&&config.tools,history:history()});
   addEvaluation(report);selected=report.id;onlyBad=false;
  }
 }catch(e){message=e.message}
 finally{working=false;repaint()}
}
document.addEventListener('change',({target:t})=>{
 if(!t.closest('#eval-center'))return;
 const k=t.id.slice(3);
 if(['partition','trial','sample'].includes(k)){
  if(k==='partition')partition=t.value;
  if(k==='sample')sample=t.value;
  if(k==='trial')trial=t.value;
  const id=t.id;t.closest('.ev-study').outerHTML=studyPanel();
  $(id).focus({preventScroll:true});return;
 }
 if(k==='history'){selected=t.value;onlyBad=false}
 else if(Object.hasOwn(config,k)&&!working)config[k]=k==='tools'?t.checked:t.value;
 else return;
 repaint();
});
document.addEventListener('input',({target:t})=>{
 if(t.matches('#eval-center [data-note]'))annotate(current().id,t.dataset.note,t.value);
});
document.addEventListener('click',({target:t})=>{
 if(t.id==='ev-run')start();
 if(t.id==='ev-filter'){onlyBad=!onlyBad;repaint()}
 if(t.id==='ev-export'){
  const link=document.createElement('a');link.download='HL-Eval-'+Date.now()+'.json';
  link.href=URL.createObjectURL(new Blob([JSON.stringify(current(),null,2)],{type:'application/json'}));
  link.click();setTimeout(()=>URL.revokeObjectURL(link.href),5000);
 }
});
