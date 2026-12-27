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
assert.ok(fixed.summary.tp>=7&&fixed.summary.fp<=1&&fixed.summary.fn<=4);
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
console.log('OK full and dynamic regression, missing denominators, failed roles, live adapter with simulated tools and invalid quote');
