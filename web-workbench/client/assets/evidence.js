// Local, deterministic tools. Inputs are restricted to parsed documents in one project.
export function parseTable(content,delimiter){
 const rows=[];let row=[],field='',quoted=false,end=false;
 function cell(){
  if(row.length>=256)throw Error('表格列数超过 256。');
  row.push(field.trim());field='';end=false;
 }
 function line(){
  if(!field&&!row.length&&!end)return;
  cell();
  if(rows.length&&row.length!==rows[0].length)throw Error('第 '+(rows.length+1)+' 条记录与表头列数不同。');
  rows.push(row);row=[];
 }
 const text=content.replace(/^\uFEFF/,'').replace(/\r\n?/g,'\n');
 if(text.length>180000)throw Error('表格超过 18 万字符，请分批导入。');
 for(let i=0;i<text.length;i++){
  const c=text[i];
  if(quoted){
   if(c!=='"')field+=c;
   else if(text[i+1]==='"'){field+=c;i++}
   else{quoted=false;end=true}
  }else if(c===delimiter)cell();
  else if(c==='\n')line();
  else if(c==='"'&&!field&&!end)quoted=true;
  else if(end||c==='"')throw Error('表格引号格式不正确。');
  else field+=c;
 }
 if(quoted)throw Error('表格存在未闭合的引号。');
 line();
 const head=rows.shift();
 if(!head||head.includes('')||new Set(head).size!==head.length)throw Error('首行需要非空且不重复的列名。');
 if(!rows.length)throw Error('表格只有表头，无法计算。');
 return {head,rows};
}
const guides={
 method:['comparison controls hypothesis','对照 基线 控制变量 消融 随机 实验组 归因 baseline control ablation'],
 data:['dataset split','样本 数据泄漏 泄漏 测试集 训练集 数据划分 划分 预处理 重复 标准化 分层 split leakage training dataset'],
 metrics:['metrics','准确率 精确率 召回率 统计显著 置信区间 F1 AUC precision recall accuracy metrics'],
 repro:['training constraints','复现 依赖 软件版本 随机种子 参数 日志 环境 seed reproducibility version']
};
export const roleLabels={method:'方法与归因',data:'数据划分',metrics:'评价指标',repro:'可复现性'};
const stop=new Set('是否 已经 以及 本次 如何 一个 采用 可以 本文 研究 实验 方案 使用 进行 提高 对于 the and for with from that this are'.split(' '));
const segmenter=new Intl.Segmenter('zh',{granularity:'word'});
function tokenize(s){
 const tokens=[];
 for(const t of segmenter.segment(s.toLowerCase()))if(t.isWordLike&&t.segment.length>1&&!stop.has(t.segment))tokens.push(t.segment);
 return tokens;
}
function frequencies(words){
 const counts=new Map();
 for(const w of words)counts.set(w,(counts.get(w)||0)+1);
 return counts;
}
// Small multilingual domain concept vectors. No remote embedding call.
const concepts=[
 ['数据泄漏','数据泄露','测试集污染','跨集','data leakage','test contamination','训练测试重叠'],
 ['划分','分区','留出','holdout','held-out','split','partition','测试集'],
 ['预处理','预处理器','标准化','归一化','imputation','normalization','preprocessing'],
 ['控制变量','混杂','消融','ablation','confound','对照','基线','baseline'],
 ['统计显著','置信区间','不确定性','confidence interval','uncertainty','显著性检验'],
 ['复现','随机种子','实验重跑','重新运行','seed','replicability','reproducibility'],
 ['精确率','查准率','precision'],['召回率','查全率','recall','sensitivity'],
 ['宏平均','macro f1','macro-f1','等权汇总'],['版本','环境','依赖','version','environment'],
 ['训练预算','算力','资源限制','computational budget','计算预算'],
 ['重复样本','重复标识','近重复','重复数据','duplicate','overlap','样本重叠']
];
function conceptVector(s){
 const t=s.toLowerCase();
 return concepts.flatMap((group,i)=>group.some(k=>t.includes(k))?[i]:[]);
}
function conceptMatch(want,text){
 if(!want.length)return {semantic:0,terms:[]};
 const lower=text.toLowerCase(),have=conceptVector(lower);
 const terms=want.filter(k=>have.includes(k)).map(k=>concepts[k].find(x=>lower.includes(x)));
 return {semantic:terms.length/Math.sqrt(want.length*(have.length||1)),terms};
}
function rerank(hits,limit){
 const fusion=new Map();
 for(const key of ['lexical','semantic']){
  hits.filter(h=>h[key]>0).sort((a,b)=>b[key]-a[key]).slice(0,Math.max(12,limit*4))
   .forEach((hit,i)=>fusion.set(hit,(fusion.get(hit)||0)+1/(21+i)));
 }
 const ranked=[...fusion].map(([hit,rrf])=>({...hit,rrf,
  score:.35*rrf*10.5+.3*hit.semantic+.25*hit.lexical/(1+hit.lexical)+.1*hit.coverage}));
 return ranked.sort((a,b)=>b.score-a.score||a.source_id.localeCompare(b.source_id));
}
export function librarySearch(query,chunks,limit){
 const want=conceptVector(query),words=[...new Set(tokenize(query))];
 const ranked=rerank(chunks.map(row=>{
  const text=(row.name+' '+row.text).toLowerCase();
  const lexical=words.filter(w=>text.includes(w)).length+(text.includes(query.toLowerCase())?4:0);
  return {row,source_id:String(row.id),lexical,...conceptMatch(want,text),coverage:Math.min(1,lexical/(words.length||1))};
 }),limit);
 const seen=new Set();
 return ranked.filter(h=>!seen.has(h.row.text)&&seen.add(h.row.text)).slice(0,limit)
  .map(h=>({...h.row,rerank:h.score,semantic:h.semantic}));
}
// BM25 over overlapping section windows. Retain the frozen text used for every citation.
export function documentSearch(plan,documents){
 const passages=[];
 for(const doc of documents){
  if(['csv','tsv'].includes(doc.kind))continue;
  for(const chunk of doc.chunks){
   const words=tokenize(chunk.text);
   if(words.length)passages.push({doc,chunk,counts:frequencies(words),n:words.length});
  }
 }
 const N=passages.length;
 if(!N)return [];
 const avg=passages.reduce((n,x)=>n+x.n,0)/N;
 const df=new Map();
 for(const p of passages)for(const k of p.counts.keys())df.set(k,(df.get(k)||0)+1);
 const merged=new Map();
 for(const [role,[keys,hints]] of Object.entries(guides)){
  const q=new Map();
  for(const [s,weight] of [[plan.question||'',0.6],[hints,1.3],[keys.split(' ').map(k=>plan[k]||'').join(' '),2]]){
   for(const word of tokenize(s).slice(0,100))q.set(word,Math.max(weight,q.get(word)||0));
  }
  const ranked=[];
  const want=conceptVector(hints+' '+keys.split(' ').map(k=>plan[k]||'').join(' '));
  for(const p of passages){
   const matched=[];let score=0,best=0,anchor='';
   for(const [word,weight] of q){
    const tf=p.counts.get(word);if(!tf)continue;
    const freq=df.get(word);
    const add=weight*Math.log(1+(N-freq+.5)/(freq+.5))*tf*2.2/(tf+1.2*(.25+.75*p.n/avg));
    score+=add;
    if(weight>=1)matched.push(word);
    if(add>best&&weight>=1){best=add;anchor=word}
   }
   const {semantic,terms}=conceptMatch(want,p.chunk.text);
   if(!matched.length&&!semantic)continue;
   if(!anchor)anchor=terms[0];
   matched.push(...terms.filter(t=>!matched.includes(t)));
   const {chunk,doc}=p;
   const pos=chunk.text.toLowerCase().indexOf(anchor);
   const start=Math.max(0,Math.min(pos-150,chunk.text.length-480));
   const text=chunk.text.slice(start,start+480);
   ranked.push({lexical:score,semantic,coverage:Math.min(1,matched.length/Math.max(1,q.size)),role,source_id:'doc:'+chunk.id,kind:'document',name:doc.name,document_id:doc.id,locator:chunk.locator+(chunk.text.length>480?' · 节选':''),url:doc.url||"",text,
    words:matched.filter(w=>text.toLowerCase().includes(w)).slice(0,6)});
  }
  const seen=new Set();let n=0;
  for(const item of rerank(ranked,3)){
   if(!item.words.length||seen.has(item.text))continue;
   seen.add(item.text);
   const key=item.source_id+'@'+item.text;
   if(!merged.has(key))merged.set(key,{...item,roles:[],hits:[]});
   const entry=merged.get(key);
   entry.roles.push(role);entry.hits.push({role,lexical:+item.lexical.toFixed(3),semantic:+item.semantic.toFixed(3),rrf:+item.rrf.toFixed(4),score:Number(item.score.toFixed(3)),words:item.words});
   if(++n===3)break;
  }
 }
 return [...merged.values()].map((x,i)=>({...x,source_id:'doc:'+i}));
}
const pct=(a,b)=>(a/b*100).toFixed(2)+'%';
const tool=(key,role,name,locator,text,detail)=>({kind:'tool',source_id:'tool:'+key,roles:[role],name,locator,text,detail});
export function datasetProfile(doc){
 const {head,rows}=doc.table;
 const counts=head.map(()=>0);
 let missing=0;
 for(const r of rows)r.forEach((x,i)=>{if(!x){missing++;counts[i]++}});
 return tool('profile','data','数据概况',doc.name,`共 ${rows.length} 行、${head.length} 列，空白单元格 ${missing} 个（${pct(missing,rows.length*head.length)}）。`,
  '不含表头，仅将去除首尾空白后为空的值计作缺失。各列空白数：'+head.map((x,i)=>x+' '+counts[i]).join('，'));
}
export function checkOverlap(train,test,key){
 const col=train.table.head.indexOf(key),other=test.table.head.indexOf(key);
 if(col<0||other<0||train.id===test.id)throw Error('请选择两个不同的表格和共同样本标识列。');
 const ids=new Map();let nonempty=0;
 train.table.rows.forEach((r,i)=>{if(r[col]){nonempty++;if(!ids.has(r[col]))ids.set(r[col],i+1)}});
 const examples=[];let valid=0,hits=0;
 test.table.rows.forEach((r,i)=>{
  const v=r[other];if(!v)return;
  valid++;
  if(ids.has(v)){hits++;if(examples.length<5)examples.push('测试 '+(i+1)+' ↔ 训练 '+ids.get(v))}
 });
 const text=valid&&ids.size?`测试集中 ${hits}/${valid} 条非空标识记录在训练集中出现，重叠率 ${pct(hits,valid)}。`:'至少一张表没有有效标识，无法判断重叠。';
 const item=tool('overlap','data','样本重叠检查',train.name+' → '+test.name+' · '+key,text,
  `按列去除首尾空白后逐字比较，区分大小写。训练标识 ${ids.size} 个，重复记录 ${nonempty-ids.size} 条，跳过训练空值 ${train.table.rows.length-nonempty} 条、测试空值 ${test.table.rows.length-valid} 条。`+
  (examples.length?'匹配示例（数据行从 1 开始，不含表头）：'+examples.join('，'):'')+' 标识重复需结合样本粒度核对，不直接证明数据泄漏。');
 if(hits)item.issue={field:'split',title:'训练集与测试集存在重复标识',severity:'high',recommendation:'核对标识是否唯一。若为同一样本，请按样本分组重新划分。',verification:'核查示例行的来源并重新计算重叠率。'};
 return item;
}
export function calculateMetrics(doc,actual,predicted){
 const {head,rows}=doc.table;
 const a=head.indexOf(actual),b=head.indexOf(predicted);
 if(a<0||b<0||a===b)throw Error('真实标签和预测标签需要选择不同的列。');
 const counts=new Map();let valid=0,correct=0;
 const bump=k=>{if(!counts.has(k))counts.set(k,{tp:0,n:0});return counts.get(k)};
 for(const row of rows){
  const x=row[a],y=row[b];if(!x||!y)continue;
  valid++;bump(x).n++;bump(y).n++;
  if(x===y){correct++;bump(x).tp++}
 }
 const macro=valid?[...counts.values()].reduce((s,c)=>s+2*c.tp/c.n,0)/counts.size:0;
 return tool('metrics','metrics','分类指标复算',doc.name+' · '+actual+' / '+predicted,
  valid?`准确率 ${correct}/${valid}（${pct(correct,valid)}），Macro-F1 ${macro.toFixed(4)}，类别数 ${counts.size}，跳过空标签 ${rows.length-valid} 行。`:'没有成对非空标签，无法计算分类指标。',
  '按单标签分类计算。标签去除首尾空白后精确比较。以真实和预测标签的并集计算各类 2TP /（真实数 + 预测数），再取算术平均。');
}
export function inspectTables(docs,cfg={}){
 const target=docs.find(d=>d.id===cfg.target&&d.table);
 const train=docs.find(d=>d.id===cfg.train&&d.table);
 if(!target)return [];
 const out=[datasetProfile(target)];
 if(train&&cfg.key)out.push(checkOverlap(train,target,cfg.key));
 if(cfg.actual&&cfg.predicted)out.push(calculateMetrics(target,cfg.actual,cfg.predicted));
 return out;
}
export function prepare(plan,docs,cfg={}){
 return [...documentSearch(plan,docs),...inspectTables(docs,cfg)];
}
