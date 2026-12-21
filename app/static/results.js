const fmt=x=>x==null?"—":Number(x.toPrecision(5)).toString();
const tidy=s=>s.points==null?fmt(s.delta):fmt(s.points)+" 个百分点";
const scripts=new Map();
function load(url) {
  if (!scripts.has(url)) scripts.set(url,new Promise((resolve,reject)=>{
    const s=document.createElement("script");
    s.onload=resolve;s.onerror=()=>{scripts.delete(url);reject(new Error("图表加载失败"));};
    s.src=url;document.head.appendChild(s);
  }));
  return scripts.get(url);
}
let cleanup=null;
export function disposePlots() {cleanup?.();cleanup=null;}
export async function drawPlots(record) {
  const bar=document.getElementById("means-graph"), dist=document.getElementById("points-graph");
  if (!record || !bar) return;
  const s=record.summary;
  const colors=["#58779a","#168479"];
  let chart;
  try {
    await load("/assets/vendor/echarts.min.js");
    if (!bar.isConnected) return;
    chart=window.echarts.init(bar,null,{renderer:"svg"});
    chart.setOption({animation:false, color:colors,grid:{left:64,right:18,top:32,bottom:35},
      xAxis:{type:"category",data:["A · 对照组","B · 实验组"],axisTick:{show:false}},
      yAxis:{type:"value",splitNumber:4,axisLabel:{formatter:fmt}},
      series:[{type:"bar",data:[s.A.mean,s.B.mean],barMaxWidth:70,colorBy:"data",
        label:{show:true,position:"top",formatter:p=>fmt(p.value)}}]});
    const observer=new ResizeObserver(()=>{chart.resize();if(window.Plotly && dist.data) window.Plotly.Plots.resize(dist);});
    observer.observe(bar);
    cleanup=()=>{observer.disconnect();chart.dispose();if(window.Plotly && dist.data) window.Plotly.purge(dist);};
    await load("/api/plotly.js");
    if (!dist.isConnected) return;
    const traces=["A","B"].map((arm,i)=>({type:"box",name:arm,y:s.samples[arm],boxpoints:"all",
      jitter:.32,pointpos:0,marker:{size:4,color:colors[i]},line:{width:1.5}}));
    await window.Plotly.newPlot(dist,traces,{margin:{l:60,b:35,t:15,r:16},showlegend:false,
      yaxis:{gridcolor:"#e0e7ef"},paper_bgcolor:"transparent",plot_bgcolor:"transparent"},
      {displaylogo:false,displayModeBar:false,responsive:true});
  } catch { (chart?dist:bar).textContent="图表暂不可用，可查看上方统计表。"; }
}
export function analysisView({state,esc,options,panel,table}) {
  const list=state.results||[], row=list.find(x=>x.id===state.analysisId)||list[0],s=row?.summary;
  const form=`<form id="analysis-form" class="form">
    <label class="wide">实验结果文件<input id="result-file" name="file" type="file" required accept=".csv,.xlsx"></label>
    <div class="wide subtle">CSV / XLSX，最大 4 MiB。每行一个独立单位，A 为对照组，B 为实验组。支持多指标长表。
    <a href="/assets/example.csv" download>下载配对样表</a></div>
    <div class="wide" id="file-summary" aria-live="polite"></div>
    <label>分析指标<select name="metric" id="analysis-metric" required><option value="">请先选择文件</option></select></label>
    <label>实验设计<select name="design"><option value="paired">配对 · 两组单位一一对应</option><option value="independent">独立 · 两组编号互不重叠</option></select></label>
    <label>指标类型<select name="kind"><option value="continuous">连续数值</option><option value="proportion">比例（0–1）</option><option value="binary">二分类（0 或 1）</option></select></label>
    <label>预期方向<select name="direction"><option value="up">越高越好</option><option value="down">越低越好</option></select></label>
    <label>失败观测<select name="failures"><option value="reject">发现失败则停止</option><option value="zero">按 0 计入</option></select></label>
    <div class="wide subtle">同一单位的多次测量先取均值。请确认单位相互独立，且指标和分组符合方案。</div>
    <div class="wide"><button type="submit" class="btn primary" id="analyze" disabled>分析并保存</button></div>
  </form>`;
  if (!s) return panel("导入实验结果",form);
  const stats=table(["组别","独立单位","均值","标准差","中位数","四分位区间"],["A","B"].map(k=>{
    const a=s[k];return [k,a.n,fmt(a.mean),fmt(a.std),fmt(a.median),fmt(a.q25)+" – "+fmt(a.q75)];
  }));
  return panel("实验分析",`<div class="card-body">
    <label>分析记录<select id="analysis-picker">${options(list.map(r=>[r.id,r.summary.metric+" · "+r.name+" · "+r.id.slice(0,8)]),row.id)}</select></label>
    <p><strong>研究假设</strong>　${esc(s.hypothesis)}</p>
    <p class="subtle">${s.design==="paired"?"配对":"独立组"} · ${s.observed} 条观测 · ${s.failed} 条失败 · ${s.direction==="up"?"越高越好":"越低越好"}</p>
    ${stats}
    <div class="analysis-strip">
      <div>B − A<strong>${tidy(s)}</strong></div>
      <div>95% 区间（原始单位）<strong>${s.ci?s.ci.map(fmt).join(" 至 "):"—"}</strong></div>
      <div>${s.test||"描述统计"}<strong>${s.p==null?"—":"p = "+fmt(s.p)}</strong></div>
    </div>
    <div class="analysis-plots"><div>组均值<div id="means-graph"></div></div><div>独立单位分布${Math.max(s.A.n,s.B.n)>500?"（每组前 500 个）":""}<div id="points-graph"></div></div></div>
    <p><b>${s.trend}</b>　${esc(s.limit)}</p>
    <button class="btn" type="button" id="use-result">带入反馈并人工判断</button>
  </div>`)+panel("导入另一份结果",form);
}
export function applyResult(row) {
  const form=document.getElementById("feedback-form"),s=row.summary;
  form.elements.experiment_id.value=row.id;
  form.elements.metric.value=s.metric.slice(0,100);
  form.elements.observed.value="A="+fmt(s.A.mean)+"，B="+fmt(s.B.mean)+"，B−A="+tidy(s);
  form.elements.expected.value=s.direction==="up"?"实验组高于对照组":"实验组低于对照组";
  form.elements.outcome.value="inconclusive";
  form.elements.note.value="关联分析 "+row.id.slice(0,8)+"，"+s.trend+"。";
  form.elements.note.focus();
}
