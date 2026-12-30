import {rows,review,compare,draft,claim,pct,report} from './resnet.js';
const $=id=>document.getElementById(id);
const {issues,sources}=review(),issue=issues[0];
let stage=0,selected='34';
const label={method:'方法',repro:'复现',metrics:'指标',data:'数据'};
$('evidence').querySelector('summary').textContent='查看 '+sources.length+' 段检索依据 · 中文转述';
$('hits').innerHTML=sources.map(e=>`<p><b>${e.locator}</b>　${e.text}</p>`).join('');
function chart(c){
 const y=v=>Math.round(20+(2900-v)*.44);

 const columns=[['plain','普通网络','#536d8a'],['residual','ResNet','#135fbe']];
 const dot=(key,i)=>{
  const x=[i?112:98,355];
  const a=rows[0][key],b=rows[1][key],color=columns[i][2];
  return `<path d="M${x[0]} ${y(a)} L355 ${y(b)}" fill="none" stroke="${color}" stroke-width="3"/>
   ${[a,b].map((v,j)=>{
    const pick=(i?c.b:c.a)===rows[j].depth;
    return `${pick?`<circle cx="${x[j]}" cy="${y(v)}" r="11" fill="${color}" opacity=".12"/>`:''}
    <circle cx="${x[j]}" cy="${y(v)}" r="5" fill="${pick?color:'#fff'}" stroke="${color}" stroke-width="2"/>
    <text x="${x[j]+(j?14:-14)}" y="${y(v)+(j?5:i?17:-7)}" text-anchor="${j?'start':'end'}" fill="${color}" font-size="15" font-weight="${pick?750:500}">${pct(v)}%</text>`;
   }).join('')}`;
 };
 const svg=`<svg viewBox="0 0 460 235" role="img" aria-label="普通网络加深后错误率上升，ResNet 加深后错误率下降。选中两点为 ${c.pair}">
  ${[25,26,27,28,29].map(v=>`<path d="M105 ${y(v*100)} H355" stroke="#dce5ee" stroke-dasharray="3 4"/>`).join('')}
  ${columns.map(([key],i)=>dot(key,i)).join('')}
  <g fill="#445774" font-size="14" text-anchor="middle"><text x="105" y="225">18 层</text><text x="355" y="225">34 层</text></g></svg>`;
 $('viz').innerHTML=`<div class="legend"><span>●　普通网络</span><span>●　ResNet</span><small>实心点为当前对照</small></div>`+svg;
 $('matrix').innerHTML=`<table><thead><tr><th>网络深度</th><th>普通网络</th><th>ResNet</th></tr></thead><tbody>${rows.map(r=>`<tr><th>${r.depth} 层</th><td class="${r.depth===c.a?'chosen':''}">${pct(r.plain)}%</td><td class="${r.depth===c.b?'chosen':''}">${pct(r.residual)}%</td></tr>`).join('')}</tbody></table>`;
}
const stat=c=>`<div class="stat"><span>${c.pair}</span><div><strong>${c.gap}</strong> 个百分点</div><small>${pct(c.plain)}% − ${pct(c.residual)}%　·　Top-1 错误率之差</small></div>`;
function render(focus=false){
 const c=stage===2?compare(selected):draft;
 chart(c);
 document.querySelectorAll('nav button').forEach((b,i)=>{if(i===stage)b.setAttribute('aria-current','step');else b.removeAttribute('aria-current')});
 const content=[
 `<div class="eyebrow">01　/　待审草稿</div>
 <h2>这句话经得起推敲吗？</h2>
 <blockquote>“${claim}”</blockquote>
 <p>这份草稿用 18 层普通网络作基线，和 34 层 ResNet 做比较。表 2 中的两个数字都引用正确，结论就成立吗？</p>
 ${stat(c)}
 <p class="muted">草稿是为演示设计的，原论文同时提供了同深度对照。</p>
 <div class="actions"><button class="primary" id="review" data-stage="1">查看四视角审查　→</button></div>`,
 `<div class="eyebrow">02　/　四视角审查 · 预设意见</div>
 <h2>一处风险，两种处理意见</h2>
 <p class="check">数据　✓　同一验证集　　指标　✓　同为 Top-1 错误率</p>
 <div class="warn">${issue.proposals.length} 条意见 → ${issues.length} 项风险　·　${issue.reason}</div>
 ${issue.proposals.map(p=>`<article><b>${label[p.dimension]} Agent</b> <span>${p.severity==='high'?'高风险':'中风险'}</span><p>${p.title}。${p.recommendation}</p></article>`).join('')}
 <details><summary>为什么合并这两条意见？</summary><p>两条都引用了「${issue.proposals[0].evidence[0].quote}」，都指向对照组的变量混杂。系统保留分歧，由你决定是否保留归因。</p></details>
 <div class="actions"><button class="primary" id="fix" data-choice="34">采纳方法意见 · 固定深度</button><button id="keep" data-choice="mixed">仅描述差异</button></div>`,
 `<div class="eyebrow">03　/　人工裁决与修订</div>
 <h2>${c.confounded?'保留观察，撤回归因':'固定深度，再看连接方式'}</h2>
 <div class="switch" aria-label="选择对照方式">${[['34','固定 34 层'],['18','固定 18 层'],['mixed','跨深度']].map(([k,v])=>`<button data-choice="${k}" aria-pressed="${k===selected}">${v}</button>`).join('')}</div>
 ${stat(c)}
 <div class="revision"><b>修订后的结论</b><p>${c.conclusion}</p></div>
 <p class="muted">${c.confounded?'若要讨论残差连接的作用，试着切换到同深度对照。':'两个深度下的差距不同。表 2 没有提供多次运行的方差，不能仅凭这张表判断统计显著性。'}</p>
 <div class="actions"><button class="primary" id="download">下载审查报告 ↓</button><button data-stage="1">返回审查</button></div>`
 ];
 $('story').innerHTML=content[stage];
 if(focus){
  if(matchMedia('(max-width:900px)').matches)$('story').scrollIntoView({block:'start'});
  $('story').focus({preventScroll:true});
 }
}
document.addEventListener('click',event=>{
 const b=event.target.closest('button');if(!b)return;
 if(b.id==='download'){
  const link=document.createElement('a');
  link.href=URL.createObjectURL(new Blob([report(selected)],{type:'text/markdown;charset=utf-8'}));
  link.download='HypothesisLab-ResNet-'+selected+'.md';link.click();
  setTimeout(()=>URL.revokeObjectURL(link.href),5000);return;
 }
 if(b.id==='restart'){stage=0;selected='34';$('evidence').open=false;render();scrollTo(0,0);return}
 if(b.dataset.choice){
  const switching=stage===2;stage=2;selected=b.dataset.choice;render(!switching);
  if(switching)document.querySelector('[aria-pressed=true]').focus({preventScroll:true});
 }else if(b.dataset.stage){stage=Number(b.dataset.stage);render(true)}
});
render();
