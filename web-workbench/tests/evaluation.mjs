import assert from 'node:assert/strict';
import {cases,evaluate,score} from '../client/assets/evaluation.js';
import {syncSession,useKey} from '../client/assets/browser-models.js?v=web3';
import worker from '../dist/server/index.js';
import {fixture} from './db.mjs';
const fixed=await evaluate(),dynamic=await evaluate({mode:'dynamic'});
assert.equal(fixed.summary.total,48);
assert.equal(fixed.summary.failed,0);
assert.deepEqual(fixed.rows.map(x=>x.pred),dynamic.rows.map(x=>x.pred));
assert.ok(dynamic.rows.some(x=>x.reused.length));
assert.deepEqual([fixed.summary.tp,fixed.summary.fp,fixed.summary.fn,fixed.summary.tn],[11,0,0,37]);
import {checkDimension} from '../client/assets/browser-review.js?v=web3';
import {ruleModel} from '../client/assets/browser-models.js?v=web3';
const check=(key,text,dimension,patch={})=>checkDimension({version:{content:{...cases[0].plan,[key]:text,...patch}},model:ruleModel},dimension,[]);
for(const note of ['禁止在测试集上调参。','在验证集选参，定稿后只在测试集运行一次。']){
 assert.deepEqual(await check('split',note,'data'),[]);
}
assert.deepEqual(await check('metrics','仅以推理耗时作为评价指标。','metrics',{question:'量化能否降低分类模型的耗时？'}),[]);
assert.deepEqual(await check('training','未记录随机种子的运行均已剔除。','repro'),[]);
assert.deepEqual(await check('training','原方案未记录种子，现已保存。','repro'),[]);
const longNote='请勿仅保留最优结果。'+'参数。'.repeat(110)+'本轮仅报告最高准确率。';
const hit=await check('metrics',longNote,'metrics');
assert.equal(hit.length,1);
assert.ok(hit[0].evidence[0].quote.includes('本轮仅报告最高准确率'));
assert.deepEqual(await check('comparison','基线用逻辑回归，实验组新增词频特征并使用逻辑回归。','method'),[]);
assert.ok(fixed.summary.recall3>=.9);
assert.equal(score([]).f1,null);
assert.equal(score([{...fixed.rows[0],failed:['method','data','metrics','repro']}]).tn,0);
assert.equal(fixed.summary.tokens,null);
await assert.rejects(()=>evaluate({model:'DeepSeek',mode:'dynamic',id:'E02'}));
const {DB}=fixture();
globalThis.window=new EventTarget();
let turn=0;
globalThis.fetch=async(url,init={})=>{
 if(url==='https://api.deepseek.com/chat/completions'){
  const b=JSON.parse(init.body);
  assert.ok(b.messages[0].content.includes('排除条件'));
  assert.equal(JSON.stringify(b).includes('"gold"'),false);
  const message=turn++?{content:JSON.stringify({findings:[{title:'选择性汇报',field:'metrics',dimension:'metrics',
   evidence:[{source_id:'plan:metrics',quote:'只报告最高'},{source_id:'doc:99',quote:'不存在'}]}]})}:
   {tool_calls:[{id:'a',type:'function',function:{name:'search_documents',arguments:'{"keywords":["宏平均"]}'}}]};
  return Response.json({usage:{prompt_tokens:8,completion_tokens:2},choices:[{message}]});
 }
 return worker.fetch(new Request('https://test.invalid'+url,{...init,headers:{...init.headers,origin:'https://test.invalid',
  'oai-authenticated-user-id':'alice','oai-authenticated-user-email':'alice@example.invalid'}}),{DB});
};
await syncSession();useKey('sk-synthetic-placeholder');
const joint=await evaluate({model:'DeepSeek',prompt:'v2',mode:'joint',tools:true,id:cases[2].id});
assert.equal(joint.summary.f1,1);
assert.equal(joint.summary.verified,1);
assert.equal(joint.summary.cited,2);
assert.equal(joint.summary.tokens,20);
assert.equal(joint.summary.selection,1);
assert.equal(joint.summary.parameters,1);
assert.equal(JSON.stringify(joint).includes('sk-synthetic'),false);
globalThis.fetch=async(url,init={})=>{
 if(url==='https://api.deepseek.com/chat/completions'){
  const b=JSON.parse(init.body);
  assert.ok(b.messages[0].content.includes('唯一主责'));
  return Response.json({choices:[{message:{content:JSON.stringify({findings:[{dimension:'metrics',field:'metrics',title:'无直接依据',
    evidence:[{source_id:'plan:comparison',quote:'基线'}]}]})}}]});
 }
 return worker.fetch(new Request('https://test.invalid'+url,{...init,headers:{...init.headers,origin:'https://test.invalid',
  'oai-authenticated-user-id':'alice','oai-authenticated-user-email':'alice@example.invalid'}}),{DB});
};
import {probe} from '../client/assets/probe-summary.js';
for(const r of Object.values(probe.runs)){
 const stats=score(r.cases.map(c=>({...c,ranks:[],calls:[]})));
 for(const k of ['tp','fp','fn','tn','failed'])assert.equal(stats[k],r.full[k]);
}
assert.equal(probe.paired.v4.total,probe.paired.v2.total);
const audited=await evaluate({model:'DeepSeek',mode:'joint',id:'E03'});
assert.equal(audited.rows[0].findings[0].judgment,'insufficient');
assert.deepEqual(audited.rows[0].pred,['metrics']);
console.log('OK full and dynamic regression, missing denominators, failed roles, live adapter with simulated tools and invalid quote');
