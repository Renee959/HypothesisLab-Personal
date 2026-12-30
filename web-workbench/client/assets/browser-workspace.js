import {unsupported,evidenceLabels} from './arbitration.js';
import {planReview,markSharing} from "./planner.js";
import {prepare,librarySearch} from "./evidence.js";
import {makeChunks,parseUpload,uploadLimit} from "./browser-documents.js?v=web3";
import {syncSession,keyGeneration,downloadModel,modelConfig,ruleModel,embeddingActive,embedTexts} from "./browser-models.js?v=web3";
import {checkDimension,dimensions,fields,issuesFor,preflight,reportText,required} from "./browser-review.js?v=web3";

let data={projects:[],versions:[],documents:[],runs:[],feedback:[],evaluations:[],drafts:[]};
export function snapshot(){return data}
function changed(){
 if(typeof window!=='undefined')window.dispatchEvent(new Event('hl-dirty'));
}
export function saveDraft(key,value){
 const old=data.drafts.find(x=>x.key===key);
 if(old?.value===value)return;
 if(value==null)data.drafts=data.drafts.filter(x=>x.key!==key);
 else if(old)old.value=value;
 else data.drafts.push({id:crypto.randomUUID(),key,value});
 changed();
}
export function addEvaluation(report){
 data.evaluations.unshift(report);changed();
}
export function annotate(report,caseId,note){
 const row=data.evaluations.find(x=>x.id===report)?.rows.find(x=>x.caseId===caseId);
 if(row){row.note=note.slice(0,500);changed()}
}
export function restore(value,fromCloud=false){
 if(value){value.evaluations??=[];value.drafts??=[]}
 if(data.projects.length)throw Error("请在空白标签页中打开备份。");
 if(!value||!Object.keys(data).every(k=>Array.isArray(value[k])))throw Error("文件结构不正确。");
 for(const group of Object.keys(data))for(const item of value[group]){
  if(!item||typeof item!=="object"||typeof item.id!=="string"||!/^[a-f0-9-]{36}$/i.test(item.id))throw Error("记录格式不正确。");
 }
 for(const run of value.runs){
  if(!["DeepSeek",ruleModel].includes(run.model)||!Array.isArray(run.steps))throw Error("未知审查类型。");
  for(const step of run.steps){
   if(!Object.hasOwn(dimensions,step.dimension)||!["queued","running","failed","completed"].includes(step.status)||!Array.isArray(step.findings))throw Error("记录格式不正确。");
   if(["queued","running"].includes(step.status))Object.assign(step,{status:"failed",error:"上次审查未完成，请手动重试。"});
  }
 }
 if(!fromCloud&&data.evaluations.length)value.evaluations=[...data.evaluations,...value.evaluations.filter(e=>!data.evaluations.some(x=>x.id===e.id))];
 data=Object.fromEntries(Object.keys(data).map(k=>[k,value[k]]));
 if(!fromCloud)changed();
}
async function records(write,work){
 const next=structuredClone(data);
 const result=work(next);
 if(write){data=next;changed()}
 return result;
}
const uid=()=>crypto.randomUUID();
const now=()=>new Date().toISOString();
const reply=(body,status=200)=>Response.json(body,{status});
const fail=(message,status=422)=>Object.assign(new Error(message),{status});
const find=(items,id)=>{
  const item=items.find(record=>record.id===id);
  if (!item) throw fail("记录不存在",404);
  return item;
};
const text=(value,max)=>String(value??"").trim().slice(0,max);
const fieldLimit=field=>field==="task_type"?120:field==="comparison"?3000:2000;
const blankPlan=content=>Object.fromEntries(Object.keys(fields).map(field=>[field,text(content?.[field],fieldLimit(field))]));
const diff=(before,after)=>Object.keys(fields).filter(key=>before[key]!==after[key])
  .map(field=>({field,before:before[field],after:after[field]}));

function addVersion(state,pid,parent,content,changes=[],runId=null,token=null) {
  const version={id:uid(),project_id:pid,parent_id:parent,source_run:runId,token,
    number:state.versions.filter(v=>v.project_id===pid).length+1,content,changes,created:now()};
  state.versions.unshift(version);
  return version;
}

function addDocument(state,pid,name,kind,url,chunks,digest="",table,parseError) {
  const existing=digest && state.documents.find(doc=>doc.project_id===pid && doc.name===name && doc.digest===digest);
  if (existing){
   if(table&&!existing.table){existing.table=table;delete existing.parseError}
   return existing.id;
  }
  const id=uid();
  state.documents.unshift({id,project_id:pid,name,kind,url,chunks,digest,...(table?{table}:{}),...(parseError?{parseError}:{}),created:now()});
  return id;
}

async function parseAttachment(filename,file) {
  const name=text(filename?.split(/[\\/]/).at(-1),160);
  if (!name || !file.size) throw fail("请选择非空文件。");
  const {kind,chunks,table,parseError}=await parseUpload(name,file);
  const digest=Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256",await file.arrayBuffer()))).join(",");
  return {name,kind,chunks,digest,table,parseError};
}

async function createProject(body) {
  const form=body instanceof FormData?body:null;
  const data=form?Object.fromEntries(form):body;
  const title=text(data?.title,100);
  if (title.length<2) throw fail("项目名称至少需要两个字符。");
  const attachments=[];
  for (const file of form?.getAll("attachments")??[]) {
    if (file instanceof File && !file.name) continue;
    if (!(file instanceof File)) throw fail("请选择有效的实验文档。");
    try {
      attachments.push(await parseAttachment(file.name,file));
    } catch (error) {
      throw fail(`无法导入「${file.name}」。${error.message}`);
    }
  }
  // Commit the project and parsed documents together, after every file is readable.
  return records(true,state=>{
    const project={id:uid(),title,objective:text(data.objective,2000),description:text(data.description,1000),created:now()};
    state.projects.push(project);
    for (const doc of attachments) addDocument(state,project.id,doc.name,doc.kind,"",doc.chunks,doc.digest,doc.table,doc.parseError);
    return project;
  });
}

const segmenter=new Intl.Segmenter("zh",{granularity:"word"});
function terms(text) {
  return new Set(Array.from(segmenter.segment(text.toLowerCase()),part=>part.isWordLike?part.segment:"").filter(Boolean));
}
const vectors=new Map();
function similarity(a,b) {return a.reduce((sum,value,i)=>sum+value*b[i],0);}
function chunksFor(state,pid) {
  return state.documents.filter(doc=>doc.project_id===pid).flatMap(doc=>doc.chunks.map(chunk=>({
    ...chunk,document_id:doc.id,name:doc.name,url:doc.url,
  })));
}
function keywordSearch(query,chunks) {
  const keys=terms(query);
  return chunks.map(chunk=>{
    const all=terms(chunk.name+" "+chunk.text);
    let score=chunk.text.includes(query)?keys.size:0;
    for (const key of keys) if (all.has(key)) score++;
    return {...chunk,score};
  }).filter(chunk=>chunk.score>0).sort((a,b)=>b.score-a.score);
}
async function search(query,chunks,limit) {
  if (!embeddingActive() || !chunks.length) return librarySearch(query,chunks,limit);
  const missing=chunks.filter(chunk=>!vectors.has(chunk.id));
  const candidateVectors=new Map(chunks.filter(chunk=>vectors.has(chunk.id)).map(chunk=>[chunk.id,vectors.get(chunk.id)]));
  for (let i=0;i<missing.length;i+=8) {
    const batch=missing.slice(i,i+8);
    const output=await embedTexts(batch.map(chunk=>chunk.text));
    batch.forEach((chunk,index)=>{
      vectors.set(chunk.id,output[index]);
      candidateVectors.set(chunk.id,output[index]);
    });
    while (vectors.size>4096) vectors.delete(vectors.keys().next().value);
  }
  const [vector]=await embedTexts([query]);
  return chunks.map(chunk=>({...chunk,similarity:similarity(vector,candidateVectors.get(chunk.id))}))
    .sort((a,b)=>b.similarity-a.similarity).slice(0,limit);
}

function runView(run) {
  const statuses=run.steps.map(step=>step.status);
  const finished=statuses.every(status=>["completed","failed"].includes(status));
  return {...run,issues:issuesFor(run),status:finished?
    (statuses.every(state=>state==="completed")?"completed":statuses.includes("completed")?"partial":"failed"):
    (statuses.every(state=>state==="queued")?"queued":"running")};
}

async function execute(runId,dimension,epoch) {
  const run=await records(true,state=>{
    const row=find(state.runs,runId);
    const step=row.steps.find(item=>item.dimension===dimension);
    if (step.status!=="queued") return null;
    step.status="running";step.waitUntil=null;step.error=null;
    step.attempts+=1;
    (step.events??=[]).push({attempt:step.attempts,started:Date.now(),outcome:"执行中",calls:[]});
    return row;
  });
  if (!run) return;
  const calls=[];
  const useTools=run.steps.find(x=>x.dimension===dimension).useTools;
  let findings=[],error=null,halt=false;
  try {
    if(run.model!==ruleModel&&epoch!==keyGeneration())throw Object.assign(Error(),{publicMessage:'本页密钥已变更，未继续调用。',halt:true});
    findings=await checkDimension(run,dimension,(run.materials??[]).filter(x=>x.roles.includes(dimension)),{useTools,calls});
  } catch (problem) {
    halt=!!problem?.halt;
    if(problem?.trace)calls.push(...problem.trace);
    error=problem?.publicMessage??(problem instanceof SyntaxError?"模型回复格式异常，可重试该视角。":"模型或资料检索未完成。请检查模型状态后重试。");
  }
  await records(true,state=>{
    const step=find(state.runs,runId).steps.find(item=>item.dimension===dimension);
    const event=step.events.at(-1);
    Object.assign(event,{elapsed:Date.now()-event.started,calls,outcome:error?"失败":"完成",error});
    Object.assign(step,{status:error?"failed":"completed",findings,error});
    if(halt)for(const other of find(state.runs,runId).steps){
     if(other.status==='queued')Object.assign(other,{status:'failed',error:'本轮已停止，此项未调用。请检查密钥和额度后重试。'});
    }
  });
}

const jobs=new Set();
async function schedule(runId,dimension,epoch) {
  const key=runId+":"+dimension;
  jobs.add(key);
  try {await execute(runId,dimension,epoch);}
  finally {jobs.delete(key);}
}
async function waitForCapacity(runId,dimension,epoch){
 for(;;){
  const step=data.runs.find(r=>r.id===runId)?.steps.find(s=>s.dimension===dimension);
  if(step?.status!=='queued')return false;
  if(epoch!==keyGeneration())return true;
  const account=await syncSession();
  const needed=step.useTools?2:1;
  if(account.remaining<needed)throw Error("个人剩余次数不足。可调整个人上限或改用规则预审。");
  const waits=account.cooldowns||[];
  if(waits.length+needed<=4)return true;
  const delay=Math.max(100,waits[waits.length+needed-5]+120);
  await records(true,s=>{
   const item=find(s.runs,runId).steps.find(x=>x.dimension===dimension);
   if(item.status==='queued')item.waitUntil=Date.now()+delay;
  });
  const until=Date.now()+delay;
  while(Date.now()<until){
   if(data.runs.find(r=>r.id===runId)?.steps.find(s=>s.dimension===dimension)?.status!=='queued'||epoch!==keyGeneration())break;
   await new Promise(done=>setTimeout(done,Math.min(500,until-Date.now())));
  }
 }
}
function submitReview(runId,selected=Object.keys(dimensions)) {
  // A browser lock prevents duplicate inference when a project is open in multiple tabs.
  const epoch=keyGeneration();
  const work=async()=>{
    const row=find(data.runs,runId);
    const queue=row.steps.filter(x=>x.status==='queued'&&selected.includes(x.dimension))
     .sort((a,b)=>Number(!a.useTools)-Number(!b.useTools));
    if(row.model===ruleModel){
     await Promise.all(queue.map(x=>schedule(runId,x.dimension,epoch)));return;
    }
    // First request checks the key. Two direct reviews may then run together, while
    // tool-enabled roles each need space for a possible second model turn.
    let first=true;
    while(queue.length){
     const next=queue.shift();
     if(!await waitForCapacity(runId,next.dimension,epoch))continue;
     const batch=[next];
     if(!first&&!next.useTools&&queue.length&&!queue[0].useTools){
      const account=await syncSession();
      if(account.remaining>=2&&account.cooldowns.length<=2)batch.push(queue.shift());
     }
     first=false;
     await Promise.all(batch.map(x=>schedule(runId,x.dimension,epoch)));
    }
  };
  const task=navigator.locks?navigator.locks.request("hypothesislab-run:"+runId,work):work();
  task.catch(problem=>records(true,s=>{
   for(const step of find(s.runs,runId).steps){
    if(selected.includes(step.dimension)&&step.status==='queued')Object.assign(step,{status:'failed',waitUntil:null,error:problem?.message?.includes('次数不足')?problem.message:'调度中断，请核实账户状态后重试。'});
   }
  }));
}
async function resumeReviews() {
  const candidates=await records(false,state=>state.runs.filter(run=>run.steps.some(step=>["queued","running"].includes(step.status))).map(run=>run.id));
  await Promise.all(candidates.map(async id=>{
    const recover=()=>records(true,state=>{
      for (const step of find(state.runs,id).steps) {
        if (["queued","running"].includes(step.status) && !jobs.has(id+":"+step.dimension)) {
          step.status="failed";
          step.error="页面已关闭或刷新，可重试此视角。";
        }
      }
    });
    if (navigator.locks) await navigator.locks.request("hypothesislab-run:"+id,{ifAvailable:true},lock=>lock?recover():null);
  }));
}

function draftRevision(run,selection) {
  if (!Array.isArray(selection) || !selection.length) throw fail("请至少选择一条建议。");
  const issues=issuesFor(run);
  const before=run.version.content;
  const content={...before};
  const changes=[];
  const seen=new Set();
  for (const id of new Set(selection)) {
    const issue=find(issues,id);
    if (!["accept","edit"].includes(issue.decision?.action)) throw fail("选中的建议尚未采纳。");
    if (seen.has(issue.field)) throw fail("每个字段只可采纳一项改写。");
    seen.add(issue.field);
    content[issue.field]=issue.decision.replacement;
    if (content[issue.field]!==before[issue.field]) changes.push({field:issue.field,title:issue.title,before:before[issue.field],after:content[issue.field]});
  }
  if (!changes.length) throw fail("没有可保存的修改。");
  return {content,changes,token:JSON.stringify(changes)};
}

const researchNotes=[
  ["基线与对照","固定数据、模型与评价流程，再比较单个因素。","https://developers.google.com/machine-learning/guides/rules-of-ml"],
  ["数据泄漏与预处理","先划分数据，再在训练集拟合预处理。为同源样本设置一致的数据分区。","https://scikit-learn.org/stable/common_pitfalls.html"],
  ["评测与复现","记录分组样本量、主指标、随机种子、运行版本与失败计分口径。","https://neurips.cc/public/guides/PaperChecklist"],
];

async function route(path,init) {
  const url=new URL(path,"https://workspace.invalid");
  const [root,id,action,item,step]=url.pathname.split("/").slice(1).map(decodeURIComponent);
  const method=init.method??"GET";
  const write=method!=="GET";
  const body=typeof init.body==="string"?JSON.parse(init.body):null;
  if (root==="config" && !write) {
    
    return reply({fields,required,dimensions,upload_limit:uploadLimit,...modelConfig()});
  }
  if (root==="models" && method==="POST" && action==="download") return downloadModel(url.searchParams.get("model")??"bge-m3");
  if (root==="projects" && !id) {
    if (!write) return reply(await records(false,state=>state.projects));
    if (method==="POST") return reply(await createProject(init.body instanceof FormData?init.body:body),201);
  }
  if (root==="projects") {
    if (action==="upload" && method==="PUT") {
      const {name,kind,chunks,digest,table,parseError}=await parseAttachment(url.searchParams.get("name"),init.body);
      return reply(await records(true,state=>{
        find(state.projects,id);
        return {id:addDocument(state,id,name,kind,"",chunks,digest,table,parseError)};
      }));
    }
    if (action==="search" && method==="POST") {
      const chunks=await records(false,state=>chunksFor(state,find(state.projects,id).id));
      const query=text(body.q,1500);
      if (query.length<2) throw fail("请输入至少两个字符。");
      return reply({results:await search(query,chunks,6)});
    }
    const result=await records(write,state=>{
      const project=find(state.projects,id);
      if (!action && !write) {
        return {...project,versions:state.versions.filter(v=>v.project_id===id),
          documents:state.documents.filter(doc=>doc.project_id===id).map(({table,...doc})=>({...doc,chunks:doc.chunks.length}))};
      }
      if (action==="versions" && method==="POST") {
        const parent=body.parent_id?find(state.versions,body.parent_id):null;
        if (parent && parent.project_id!==id) throw fail("方案不属于此项目。",404);
        const content=blankPlan(body.content);
        const changes=parent?diff(parent.content,content):[];
        return parent && !changes.length?parent:addVersion(state,id,parent?.id??null,content,changes);
      }
      if (action==="compare" && !write) {
        const before=find(state.versions,url.searchParams.get("before"));
        const after=find(state.versions,url.searchParams.get("after"));
        if (before.project_id!==id || after.project_id!==id) throw fail("版本不属于此项目。",404);
        return {before,after,changes:diff(before.content,after.content)};
      }
      if (action==="knowledge" && method==="POST") {
        const missing=researchNotes.filter(([name])=>!state.documents.some(doc=>doc.project_id===id && doc.name===name));
        for (const [name,content,source] of missing) addDocument(state,id,name,"text",source,makeChunks([["正文",content]]));
        return {added:missing.length};
      }
      if (action==="documents" && item) {
        const doc=find(state.documents.filter(doc=>doc.project_id===id),item);
        if (method==="DELETE") {
          state.documents=state.documents.filter(record=>record.id!==item);
          for (const chunk of doc.chunks) vectors.delete(chunk.id);
          return null;
        }
        if (!write) return doc;
      }
      if (action==="documents" && method==="POST") {
        const name=text(body.name,160);
        const source=text(body.url,1000);
        if (!name || (source && !/^https?:\/\/\S+$/i.test(source))) throw fail("请填写资料名称与有效的来源链接。");
        return {id:addDocument(state,id,name,"text",source,makeChunks([["正文",text(body.content,180000)]]))};
      }
      throw fail("功能不可用",404);
    });
    return result===null?new Response(null,{status:204}):reply(result);
  }
  if (root==="versions") {
    const result=await records(write,state=>{
      const version=find(state.versions,id);
      if (action==="preflight" && !write) return preflight(version.content);
      if (action==="feedback") {
        if (!write) return state.feedback.filter(entry=>entry.version_id===id);
        const data={metric:text(body.metric,100),observed:text(body.observed,250),expected:text(body.expected,250),
          note:text(body.note,2000),outcome:body.outcome,issue_id:body.issue_id??null};
        if (!data.metric || !data.observed || !data.note || !["supports","contradicts","inconclusive"].includes(data.outcome)) throw fail("请填写指标、实测值和验证记录。");
        if (data.issue_id && !state.runs.some(run=>(run.id===version.source_run || run.version_id===id) &&
          issuesFor(run).some(issue=>issue.id===data.issue_id))) throw fail("所选风险不属于这个方案版本。");
        if (data.issue_id) {
          const matches=state.runs.filter(run=>run.id===version.source_run || run.version_id===id);
          data.issue_title=matches.flatMap(issuesFor).find(row=>row.id===data.issue_id)?.title;
        }
        const entry={id:uid(),version_id:id,number:version.number,data,created:now()};
        state.feedback.unshift(entry);
        return entry;
      }
      if (action==="runs") {
        if (!write) return state.runs.filter(run=>run.version_id===id).map(({sources,steps,materials,...run})=>run);
        if (!preflight(version.content).ready) throw fail("请补齐必填字段。");
        const model=body.model??ruleModel;
        if (!modelConfig().review_models.some(entry=>entry.name===model && entry.ready)) throw fail("请先在浏览器中准备该审查模型。");
        const duplicate=state.runs.find(run=>run.version_id===id && run.request_id===body.request_id);
        if (duplicate) return {id:duplicate.id};
        const materials=markSharing(prepare(version.content,state.documents.filter(d=>d.project_id===version.project_id),body.checks),body.allowed,model);
        const workflow=planReview(state.runs,version,model,materials,{...body,versions:state.versions});
        if(model!==ruleModel&&workflow.max>(body.budget??4))throw fail("执行计划已改变，请重新确认调用上限。");
        const run={...workflow,arbitration:1,materials,id:uid(),version_id:id,version,model,request_id:body.request_id,created:now(),decisions:{},
          sources:[],
          };
        state.runs.unshift(run);
        return {id:run.id,schedule:true};
      }
      throw fail("功能不可用",404);
    });
    if (result.schedule) submitReview(result.id);
    return reply(result);
  }
  if (root==="runs") {
    const result=await records(write,state=>{
      const run=find(state.runs,id);
      if (!action && !write) {
        const {sources,...view}=runView(run);
        return view;
      }
      if (action==="report" && !write) {
        const revisions=state.versions.filter(version=>version.source_run===id);
        const versionIds=new Set([run.version_id,...revisions.map(version=>version.id)]);
        return reportText(run,revisions,state.feedback.filter(entry=>versionIds.has(entry.version_id)));
      }
      if(action==="stop"&&method==="POST"){
       for(const step of run.steps)if(step.status==="queued")Object.assign(step,{status:"failed",waitUntil:null,error:"已手动停止，此项未调用。"});
       return {id};
      }
      if (action==="retry" && method==="POST") {
        const record=run.steps.find(row=>row.dimension===item);
        if (!record) throw fail("审查视角不存在。",404);
        if (record.status!=="failed") return {id};
        if (!modelConfig().review_models.some(model=>model.name===run.model && model.ready)) throw fail("请在右上角审查方式中填写个人 API Key。");
        if(run.steps.some(s=>['running','queued'].includes(s.status)))throw fail('请等本轮结束后再重试。');
        record.status="queued";record.waitUntil=null;record.error=null;
        return {id,retry:true};
      }
      if(action==="issues"&&step==="rating"&&method==="PUT"){
        if(run.arbitration!==1)throw fail('请在新版审查中复核。');
        const issue=find(issuesFor(run),item);
        const proposal=find(issue.proposals,body.proposal_id);
        if(!proposal.evidence.length||!Object.hasOwn(evidenceLabels,body.verdict))throw fail('请选择有原文的意见和有效评级。');
        (run.ratings??={})[proposal.id]=body.verdict;
        const d=issue.decision;
        if(unsupported({rating:body.verdict})&&d?.proposal_id===proposal.id&&['accept','edit','resolve'].includes(d.action)){
          Object.assign(d,{action:'evidence',replacement:'',updated:now()});
        }
        return find(issuesFor(run),item);
      }
      if (action==="issues" && step==="decision" && method==="PUT") {
        const issue=find(issuesFor(run),item);
        const chosen=body.proposal_id??issue.proposals[0].id;
        const proposal=find(issue.proposals,chosen);
        if(unsupported(proposal)&&['accept','edit','resolve'].includes(body.action))throw fail('引文与意见无关或矛盾，须先补证或选择其他意见。');
        const note=text(body.note,1500);
        if (!["accept","edit","reject","evidence","defer","resolve","reset"].includes(body.action)) throw fail("请选择处理方式。");
        if(issue.conflict&&['accept','edit','resolve'].includes(body.action)&&(!note||!body.proposal_id))throw fail("存在分歧，请选择一条意见并填写裁决依据。");
        const needsNote=["reject","evidence","defer","resolve"].includes(body.action);
        if (needsNote && !note) throw fail("请填写处理说明。");
        const replacement=body.action==="accept"?proposal.replacement:body.action==="edit"?text(body.replacement,fieldLimit(issue.field)):"";
        if (["accept","edit"].includes(body.action) && !replacement) throw fail("请填写修改后的字段内容。");
        run.decisions[item]={...body,note,replacement,proposal_id:chosen,updated:now()};
        return find(issuesFor(run),item);
      }
      if (action==="preview" && method==="POST") return draftRevision(run,body);
      if (action==="revisions" && method==="POST") {
        const existing=state.versions.find(version=>version.source_run===id && version.token===body.token);
        if (existing) return existing;
        const draft=draftRevision(run,body.selected);
        if (draft.token!==body.token) throw fail("审查决定已更新，请重新预览。",409);
        return addVersion(state,run.version.project_id,run.version_id,draft.content,draft.changes,id,body.token);
      }
      throw fail("功能不可用",404);
    });
    if (result.retry) submitReview(id,[item]);
    return typeof result==="string"?new Response(result,{headers:{"Content-Type":"text/markdown;charset=utf-8"}}):reply(result);
  }
  throw fail("功能不可用",404);
}

let startup;
export async function browserFetch(path,init={}) {
  try {
    startup??=resumeReviews().catch(error=>{startup=undefined;throw error;});
    await startup;
    return await route(path,init);
  } catch (error) {
    return reply({detail:error.message??"浏览器操作失败，请重试。"},error.status??422);
  }
}
