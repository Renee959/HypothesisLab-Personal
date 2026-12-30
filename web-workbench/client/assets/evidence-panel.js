import {snapshot} from './browser-workspace.js?v=web3';
import {documentSearch,inspectTables,roleLabels} from './evidence.js';
const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const roles=x=>x.roles.map(r=>roleLabels[r]).join(' · ');
let tables=[],checks={},excerpts=[],tools=[],owner,cloud=false;
function pick(key,label,options,placeholder){
 const choices=options.map(x=>typeof x==='string'?[x,x]:x);
 if(!choices.some(([value])=>value===checks[key]))checks[key]='';
 return `<label>${label}<select data-tool-key="${key}" id="check-${key}"><option value="">${placeholder}</option>${choices.map(([v,l])=>`<option value="${esc(v)}" ${checks[key]===v?'selected':''}>${esc(l)}</option>`).join('')}</select></label>`;
}
function toolControls(){
 if(!tables.length)return '<p class="subtle">导入带表头的 CSV 或 TSV 后，可检查缺失值、样本重叠及分类指标。</p>';
 let form=pick('target','待检查表 / 测试集',tables.map(d=>[d.id,d.name]),'选择表格');
 const target=tables.find(d=>d.id===checks.target);
 if(target){
  const head=target.table.head;
  const options=tables.filter(d=>d!==target).map(d=>[d.id,d.name]);
  if(options.length)form+=pick('train','训练集',options,'不比较重叠');
  const train=tables.find(d=>d.id===checks.train&&d!==target);
  if(train){
   const common=head.filter(k=>train.table.head.includes(k));
   form+=pick('key','共同样本标识列',common,common.length?'选择同一标识列':'没有同名列');
  }
  form+=pick('actual','真实标签',head,'不复算指标');
  if(checks.actual)form+=pick('predicted','预测标签',head.filter(k=>k!==checks.actual),'选择预测列');
 }
 return '<div class="check-picks">'+form+'</div>';
}
function card(item,preview){
 const name=esc(item.name),id=esc(item.source_id);
 const selection=preview&&cloud?`<label class="permit"><input type="checkbox" value="${id}" data-share>允许发送${item.kind==='tool'?'摘要':'片段'}</label>`:'';
 const record=preview?'':`<span class="subtle">${item.shared?'允许发送':'仅本地'}</span>`;
 const ranking=item.hits?.map(x=>roleLabels[x.role]+(x.lexical==null?' · BM25 '+x.score:' · BM25 '+x.lexical+' · 概念相似 '+x.semantic+' · 融合 '+x.rrf+' · 重排 '+x.score)+' · '+x.words.join(' / ')).join('；');
 return `<article class="material" data-source="${id}"><div class="material-top"><strong>${name}</strong>${selection}${record}</div>
 <small>${esc(roles(item))}　/　${esc(item.locator)}</small>
 <p>${esc(item.text)}</p>${ranking||item.detail?`<details><summary>${ranking?'匹配依据':'核算方法与记录定位'}</summary><p>${esc(ranking||item.detail)}</p></details>`:''}</article>`;
}
function tableBlock(){
 const form=toolControls();
 tools=inspectTables(tables,checks);
 return form+tools.map(x=>card(x,true)).join('');
}
export function evidencePanel(plan,model){
 const docs=snapshot().documents.filter(d=>d.project_id===plan.project_id);
 const invalid=docs.filter(d=>['csv','tsv'].includes(d.kind)&&!d.table);
 tables=docs.filter(d=>d.table&&Array.isArray(d.table.rows)&&Array.isArray(d.table.head));
 if(owner!==plan.id){checks={};owner=plan.id}
 if(!tables.some(x=>x.id===checks.target))checks={};
 if(!tables.some(x=>x.id===checks.train))checks.train=checks.key='';
 excerpts=documentSearch(plan.content,docs);
 cloud=model==='DeepSeek';
 return `<section class="check-lab" id="lab-inspect">
 <h3>审查依据</h3>
 <p class="subtle">${cloud?'默认只提交方案字段。勾选后会把对应片段或数值摘要交给相关视角，原表不随附。导出报告会包含本地候选片段和计算结果。':'仅在本页检索与计算。规则预审不调用模型。导出报告会包含候选片段和计算结果。'}</p>
 <details class="passages" ${cloud&&excerpts.length?'open':''}><summary>项目资料检索 · ${excerpts.length} 个候选片段</summary>
 ${excerpts.length?excerpts.map(x=>card(x,true)).join(''):'<p class="subtle">没有匹配的非表格资料。请在研究资料库中添加与本方案相关的论文或说明。</p>'}</details>
 <h4>本地数据检查</h4><div id="table-check">${tableBlock()}</div>
 ${invalid.map(d=>`<p>${esc(d.name)} · ${esc(d.parseError||'请重新导入原表以保留列结构。')}</p>`).join('')}
 </section>`;
}
document.addEventListener('change',e=>{
 const key=e.target.dataset.toolKey;
 if(!['target','train','key','actual','predicted'].includes(key))return;
 if(key==='target')checks={};
 if(key==='train')checks.key='';
 if(key==='actual')checks.predicted='';
 checks[key]=e.target.value;
 document.getElementById('table-check').innerHTML=tableBlock();
 document.getElementById('check-'+key)?.focus();
});
export function previewItems(){return [...excerpts,...tools]}
export function currentChecks(){
 const selected=new Set([...document.querySelectorAll('#lab-inspect [data-share]:checked')].map(el=>el.value));
 const allowed=cloud?[...excerpts,...tools].filter(x=>selected.has(x.source_id)).map(({source_id,text,roles})=>({source_id,text,roles})):[];
 return {checks:{...checks},allowed};
}
export function historyPanel(run){
 const entries=run.materials||[];
 if(!entries.length)return '';
 const n=entries.filter(x=>x.kind==='tool').length;
 return `<details class="check-lab history"><summary>审查依据 · ${entries.length-n} 个候选片段，${n} 项本地计算</summary>
 <p class="subtle">这里保留审查时的片段与计算结果。仅在风险详情中列出的引文通过了原文核对，内容是否支持判断仍需人工确认。</p>
 ${entries.map(x=>card(x,false)).join('')}</details>`;
}
export function highlight(run,ref){
 const item=run?.materials?.find(x=>x.source_id===ref.source_id);
 if(!item||!ref.quote)return '';
 const i=item.text.indexOf(ref.quote);
 if(i<0)return '';
 return `<details class="quote-context"><summary>${item.kind==='tool'?'查看核算依据':'查看片段原文'}</summary>
 <p>${esc(item.text.slice(0,i))}<mark>${esc(ref.quote)}</mark>${esc(item.text.slice(i+ref.quote.length))}</p>
 ${item.detail?`<p>${esc(item.detail)}</p>`:''}</details>`;
}
