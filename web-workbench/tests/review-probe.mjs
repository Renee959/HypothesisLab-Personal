// Offline Worker adapter. Standard input contains only synthetic test responses.
import fs from 'node:fs';
import worker from '../dist/server/index.js';
import {fixture} from './db.mjs';
import {cases,evaluate} from '../client/assets/evaluation.js';
import {syncSession,useKey} from '../client/assets/browser-models.js?v=web3';
const {prompt,answers={},ids}=JSON.parse(fs.readFileSync(0,'utf8'));
globalThis.window=new EventTarget();
const records=[];
const pairs=[
 ['验证集选参',{split:'按客户切分。仅在验证集上搜索正则系数，测试集只在定稿后评估一次。'},[]],
 ['测试回流',{controls:'根据测试集的宏 F1 选择最优阈值，最终仍在这批数据上计分。'},['data']],
 ['混杂',{comparison:'对照只用正文，实验组额外加入标题，且将训练数据扩增三倍。只把差异归因于标题。',controls:'使用相同优化器。'},['method']],
 ['多次报告',{metrics:'不采用仅记录最高值的方式。报告五次宏平均 F1 的均值、标准差和每次结果。'},[]],
 ['执行不可还原',{training:'随机打乱后训练，运行后删除全部配置和种子记录，无法重新生成划分。'},['repro']],
 ['评价对象改变',{metrics:'唯一评价量为单次请求的内存占用，不统计分类预测是否正确。'},['metrics']],
 ['两个独立缺陷',{split:'测试集参与拟合标准化参数，之后在该测试集上评估。',metrics:'运行十次，仅保留最好一次的宏 F1。'},['data','metrics']],
 ['已修正',{training:'过去未记录种子。此次固定随机种子 42，保存环境镜像和完整配置，记录每次执行。'},[]]
];
pairs.forEach(([title,patch,gold],i)=>cases.push({id:'X0'+(i+1),title,plan:{...cases[0].plan,...patch},gold}));
for(const {id} of cases){
 if(ids&&!ids.includes(id))continue;
 const {DB}=fixture(),payloads=[];
 globalThis.fetch=async(url,init={})=>{
  if(url==='https://api.deepseek.com/chat/completions'){
   const i=payloads.length;
   payloads.push(JSON.parse(init.body));
   if(!answers[id])return Response.json({choices:[{message:{content:'{"findings":[]}'}}]});
   return answers[id][i]?Response.json(answers[id][i]):new Response('',{status:503});
  }
  if(!['/api/review','/api/account'].includes(url))throw Error('Unexpected route');
  return worker.fetch(new Request('https://test.invalid'+url,{...init,headers:{...init.headers,origin:'https://test.invalid',
   'oai-authenticated-user-id':'alice','oai-authenticated-user-email':'alice@example.invalid'}}),{DB});
 };
 await syncSession();useKey('sk-synthetic-placeholder');
 const r=await evaluate({mode:'fixed',id,model:'DeepSeek',prompt});
 const {gold,pred,failed,findings,errors}=r.rows[0];
 records.push({id,payloads,gold,pred,failed,errors,findings:findings.map(({dimension,field,judgment,title,evidence})=>({dimension,field,judgment,title,quotes:evidence.map(x=>x.quote)}))});
}
console.log(JSON.stringify(records));
