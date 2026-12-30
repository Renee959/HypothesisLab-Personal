import {plan,docs,review,compare,source,title,pct,claim,choices} from './resnet.js';
import {prepare} from './evidence.js';
import {planReview} from './planner.js';
import {issuesFor} from './browser-review.js?v=web3';

export const paperId='resnet-paper';
const model='教学演示 · 预设审查意见';
export function seedPaper(db){
 if(db.projects.length||db.versions.length||db.runs.length||db.documents.length)throw Error('演示需要独立的空工作区。');
 const created=new Date().toISOString();
 const project={id:paperId,title:'ResNet · 残差连接与分类错误率',objective:plan.question,created,
  description:'根据论文表 2 复核一份实验草稿。草稿把跨深度差异归因于残差连接。打开待处理风险核对证据，再到「实验探索与反馈」比较同深度结果。'};
 const version={id:'paper-v1',project_id:paperId,parent_id:null,number:1,changes:[],source_run:null,created,
  content:{...plan,hypothesis:'固定网络深度时，残差连接能降低 Top-1 错误率。',task_type:'图像分类',
   dataset:'ImageNet 2012 验证集（5 万张图像）',split:'使用相同的官方验证集评估两组模型。',
   comparison:plan.comparison+'。草稿结论：'+claim,controls:'两组均采用相同训练与评估协议，草稿未固定网络深度。',
   training:'SGD，初始学习率 0.1，批大小 256。',constraints:'复核论文表 2 的公开结果，不重新训练。'}};
 const documents=docs.map((d,i)=>({...structuredClone(d),name:[title+' · 表 2','ImageNet 分类协议 · §4.1','训练与评估设置 · §3.4'][i],
  created,project_id:paperId,kind:'text'}));
 const materials=prepare(version.content,documents,{});
 const run={...planReview([],version,model,materials),id:'paper-review',version,version_id:version.id,created,
  model,arbitration:1,materials,sources:[],decisions:{}};
 const {findings}=review();
 const table=documents[0].chunks[0];
 for(const step of run.steps){
  step.status='completed';
  step.findings=findings.filter(f=>f.dimension===step.dimension).map(f=>({
   ...f,rationale:'普通网络 18 层的错误率为 27.94%，ResNet 34 层为 25.03%。两项条件均有变化，2.91 个百分点的差异无法单独归因于残差连接。',
   verification:'在同一验证集上，分别比较 18 层和 34 层两组网络的 Top-1 错误率。',
   replacement:f.dimension==='method'?'固定为 34 层，比较普通网络与 ResNet，其他训练和评估条件保持一致。':'保留普通网络 18 层与 ResNet 34 层的描述性比较，不据此估计残差连接的独立贡献。',
   evidence:[...f.evidence,{kind:'document',source_id:'doc:'+table.id,document_id:documents[0].id,
     name:'论文表 2（中文转述）',url:source,locator:table.locator,quote:table.text}]
  }));
 }
 const issue=issuesFor(run)[0];
 db.projects.push(project);db.versions.push(version);db.documents.push(...documents);db.runs.push(run);
 db.feedback.push({id:'paper-observation',version_id:version.id,number:1,created,
  data:{...observation('mixed'),issue_id:issue.id,issue_title:issue.title}});
 return true;
}
export function observation(id){
 const result=compare(id);
 return {metric:'ImageNet Top-1 错误率',observed:pct(result.plain)+'% → '+pct(result.residual)+'%',
  expected:'同深度下错误率下降',outcome:result.confounded?'inconclusive':'supports',
  note:'论文表 2 · '+result.pair+'。'+result.conclusion+' 数值取自论文，未重新训练。'};
}
export function paperCompare(){
 return `<div class="card-body"><div class="control picker">
 <label for="paper-contrast">论文表 2 · 对照条件</label>
 <select id="paper-contrast">${choices.map(c=>`<option value="${c.id}" ${c.id==='34'?'selected':''}>${c.label}</option>`).join('')}</select>
 <button type="button" class="btn mini" id="paper-fill">填入反馈表单</button>
 <a class="inline-action" href="${source}" target="_blank" rel="noopener">核对论文原文 ↗</a>
 </div><p id="paper-result" aria-live="polite">${observation('34').note}</p></div>`;
}
