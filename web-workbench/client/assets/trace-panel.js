import {planReview,markSharing} from './planner.js';
import {previewItems,currentChecks} from './evidence-panel.js';
import {snapshot} from './browser-workspace.js?v=web3';
import {roleLabels} from './evidence.js';
import {fields} from './browser-review.js?v=web3';
const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const el=id=>document.getElementById(id);
let previewVersion,previewModel;
const why=s=>s.reused?'沿用 v'+s.reused:s.touched?.length?s.touched.map(k=>fields[k]).join('、')+'变更':s.reason;
const n=x=>Number.isFinite(x)?x:0;
const timing=v=>v==null?'—':n(v)<1000?n(v)+' ms':(n(v)/1000).toFixed(1)+' s';
export function estimate(version,model,allow=[],full=false,tools=false){
 const items=markSharing(previewItems(),allow,model);
 return planReview(snapshot().runs,version,model,items,{full,tools,versions:snapshot().versions});
}
export function controls(version,model){
 previewVersion=version;previewModel=model;
 const plan=estimate(version,model);
 return `<section class="review-plan" aria-label="执行计划"><div class="flow-head"><h3>执行计划</h3>
 <div class="flow-options">${plan.base?'<label><input type="checkbox" id="review-full">全部重查</label>':''}
 ${model==='DeepSeek'?'<label><input id="review-tools" type="checkbox">按需调用工具</label>':''}</div></div>
 <div id="plan-summary">${summary(plan)}</div></section>`;
}
function summary(plan){
 const reused=plan.steps.filter(s=>s.reused).length;
 return `<p class="flow-estimate">执行 ${4-reused} 项 · 沿用 ${reused} 项 · ${plan.max?(plan.min===plan.max?plan.max:plan.min+'–'+plan.max)+' 次模型调用':'不调用模型'}</p>
 <div class="plan-roles">${plan.steps.map(s=>`<div><b>${roleLabels[s.dimension]}</b><small>${esc(why(s))}${s.useTools&&!s.reused?' · 按需取证':''}</small></div>`).join('')}</div>
 ${plan.memory?.length?`<details class="project-memory"><summary>项目记忆 · ${plan.memory.length} 条历史处理</summary>
 <p>仅检索本项目同一版本链最近 90 天的决定。记忆只影响复查安排，不充当证据，不发送给模型。</p>
 ${plan.memory.map(m=>`<p>v${n(m.number)} · ${esc(m.title)} · ${esc(({accept:'采纳',edit:'改写',reject:'驳回',defer:'暂缓',evidence:'补证',resolve:'已处理'})[m.action])} · ${m.retry?'重新审查':'仅作提示'}</p>`).join('')}</details>`:''}
 ${plan.base?'<p class="subtle">基于父版本 v'+n(plan.base)+'。沿用项保留原发现，人工决定需重新确认。跨字段影响不确定时请选择全部重查。</p>':''}
 ${previewModel==='DeepSeek'?'<p class="subtle">开启按需调用后，模型可检索勾选的片段或读取已选的计算摘要。每个取证视角最多加 1 次调用，计入每日额度。每分钟最多 4 次，达到频率限制时需保持页面打开等待。</p>':''}`;
}
export function launchPlan(version,model){
 const opts=currentChecks();
 const full=!!el('review-full')?.checked,tools=!!el('review-tools')?.checked;
 const plan=estimate(version,model,opts.allowed,full,tools);
 return {plan,options:{...opts,full,tools,budget:plan.max}};
}
document.addEventListener('change',e=>{
 if(!el('plan-summary')||!e.target.matches('#review-full,#review-tools,[data-tool-key],[data-share]'))return;
 el('plan-summary').innerHTML=summary(launchPlan(previewVersion,previewModel).plan);
});
const resultLabel={success:'成功',invalid_result:'返回格式无效',upstream:'上游失败',timeout:'超时',unavailable:'服务不可用'};
const toolName={search_documents:'检索授权片段',read_calculation:'读取计算摘要'};
export function tracePanel(run){
 if(!run.flowVersion)return '';
 const events=run.steps.flatMap(s=>s.events||[]);
 const calls=events.flatMap(e=>e.calls);
 const used=calls.reduce((total,c)=>total+n(c.input)+n(c.output),0);
 const complete=calls.every(c=>c.input!=null&&c.output!=null);
 const origin=Math.min(...events.map(e=>n(e.started)));
 const wall=events.length?Math.max(1,...events.map(e=>n(e.started)-origin+n(e.elapsed))):1;
 const count=run.steps.filter(s=>s.reused).length;
 const queue=run.steps.some(s=>s.status==='queued');
 const stats=`<div class="flow-head"><h3>执行追踪</h3>${queue?'<button class="btn mini" data-action="stop-queue">停止后续任务</button>':''}</div>
 <p class="flow-estimate">${esc(run.model)} · 沿用 ${count} 项 · 已记录 ${calls.length} 次模型调用 · ${calls.flatMap(c=>c.tools).length} 次模型取证${calls.length?' · '+used.toLocaleString()+' Token'+(complete?'':'（部分用量缺失）'):''}</p>`;
 const rows=run.steps.map(s=>{
  const items=run.materials.filter(x=>x.roles.includes(s.dimension));
  const refs=s.findings.flatMap(f=>f.evidence);
  const label=s.reused?'沿用':s.status==='running'?'执行中':s.status==='queued'?(s.waitUntil?'等待限流解除':'排队中'):s.status==='failed'?'未完成':'完成';
  const bars=(s.events||[]).map(e=>`<i style="left:${Math.min(99,Math.max(0,(n(e.started)-origin)/wall*100))}%;width:${Math.min(100,Math.max(1,n(e.elapsed)/wall*100))}%"></i>`).join('');
  const evidence=items.map(x=>x.source_id+' · '+x.name+(x.shared?'（授权）':'（本地）')).join('，');
  return `<details class="flow-row" data-role="${esc(s.dimension)}"><summary><span>${esc(roleLabels[s.dimension])}</span><span class="flow-bar">${bars}</span><span>${label}</span><span>${timing(s.events?.at(-1)?.elapsed)}</span></summary>
   <p>${esc(why(s))} · ${s.findings.length} 项发现 · ${refs.length} 条核对引文</p>
   ${s.waitUntil&&s.status==='queued'?'<p>预计 '+esc(new Date(s.waitUntil).toLocaleTimeString())+' 后重新检查调用额度。</p>':''}
   ${evidence?'<p>'+esc(evidence)+'</p>':''}
   ${(s.events||[]).map(e=>`<p>第 ${n(e.attempt)} 次 · ${esc(e.outcome)} · ${timing(e.elapsed)} ${esc(e.error)}</p>
    ${e.calls.map(c=>`<p class="flow-call">请求 ${esc(c.request_id)} · ${esc(resultLabel[c.status]||c.status)} · ${timing(c.elapsed)} · 输入 ${esc(c.input??'—')} / 输出 ${esc(c.output??'—')} Token
     ${c.tools.map(t=>`<br>${esc(toolName[t.name])} → ${esc(t.sources.join('、')||'未命中')}`).join('')}</p>`).join('')}`).join('')}
   </details>`;
 }).join('');
 return `<section class="review-plan run-trace" aria-label="执行追踪">${stats}${rows}<small>时间条按本轮执行顺序排列，耗时为最近一次尝试。展开可查看请求与取证记录。</small></section>`;
}
