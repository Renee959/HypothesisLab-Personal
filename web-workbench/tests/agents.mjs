import assert from 'node:assert/strict';
import worker from '../dist/server/index.js';
import {fixture} from './db.mjs';
import {planReview,flowVersion} from '../client/assets/planner.js';
const plan={question:'文本分类',hypothesis:'提高指标',dataset:'公开数据',task_type:'分类',metrics:'准确率',comparison:'不同词表',constraints:'1 GB'};
const parent={project_id:'project',id:'1',number:1,content:plan};
const child={...parent,id:'2',parent_id:'1',number:2,content:{...plan,constraints:'2 GB'}};
const first=planReview([],parent,'DeepSeek',[]);
assert.equal(first.max,4);
const previous={...first,version:parent,version_id:'1',model:'DeepSeek',materials:[],steps:first.steps.map(x=>({...x,status:'completed'}))};
const next=(items=[],opts={},base=previous)=>planReview([base],child,'DeepSeek',items,opts);
assert.equal(next().max,1);
assert.deepEqual(next().steps.filter(x=>!x.reused).map(x=>x.dimension),['repro']);
assert.equal(next([],{full:true}).min,4);
assert.equal(next([],{}, {...previous,flowVersion:'old'}).min,4);
assert.equal(next([],{}, {...previous,version:{...parent,project_id:'other'}}).min,4);
const failed=structuredClone(previous);failed.steps[0].status='failed';assert.equal(next([],{},failed).min,2);
const dep=structuredClone(previous);dep.steps[1].findings=[{field:'dataset',evidence:[{source_id:'plan:constraints'}]}];
assert.equal(next([],{},dep).min,2);
const source={source_id:'doc:0',roles:['metrics'],text:'测试集应报告宏平均 F1',shared:true};
assert.equal(next([source],{tools:true}).max,3);
assert.equal(next([source],{tools:true}).min,2);
assert.equal(next([source],{},{...previous,materials:[{...source,shared:false}]}).min,2);
assert(flowVersion);
console.log('OK incremental planning, failed roles, cited dependencies, changed grants and explicit full run');
const {DB,db}=fixture();
const root='https://test.invalid';
const env={DB};
const auth=name=>({'oai-authenticated-user-id':name,'oai-authenticated-user-email':name+'@example.invalid'});
const send=async(name,reqId=crypto.randomUUID())=>{
 const session=await (await worker.fetch(new Request(root+'/api/account',{headers:auth(name)}),env)).json();
 const body={plan,dimension:'评价指标',apiKey:'sk-fake-testing-local',useTools:true,evidence:[{source_id:source.source_id,text:source.text},{source_id:'tool:metrics',text:'准确率 4/5'}]};
 return worker.fetch(new Request(root+'/api/review',{method:'POST',headers:{...auth(name),origin:root,'content-type':'application/json','x-hl-action':'1','x-hl-review':'1','x-hl-account':session.stamp,'x-hl-request':reqId},body:JSON.stringify(body)}),env);
};
let mode='valid',hits=0;
const call=(name,args,id)=>({id,type:'function',function:{name,arguments:JSON.stringify(args)}});
globalThis.fetch=async(url,opts)=>{
 hits++;
 const {messages,tools}=JSON.parse(opts.body);
 assert.equal(url,'https://api.deepseek.com/chat/completions');
 assert(!opts.body.includes('sk-fake'));
 let message;
 if(tools){
  assert.equal(messages.length,2);assert(!opts.body.includes(source.text));
  const good=call('search_documents',{keywords:['宏平均']},'c1');
  const values=call('read_calculation',{source_id:'tool:metrics'},'c2');
  const bad=call('read_calculation',{source_id:'tool:overlap'},'c3');
  const unknown=call('other_tool',{},'c4');
  const options={valid:[good,values],unauthorized:[bad],unknown:[unknown],empty:[call('search_documents',{keywords:['不存在']},'c5')],duplicate:[good,good],loop:[good]};
  message={tool_calls:options[mode],reasoning_content:'not for audit',content:null};
 }else{
  assert.equal(messages[2].role,'assistant');
  assert(!opts.body.includes('not for audit'));assert.equal(messages[3].tool_call_id,messages[2].tool_calls[0].id);
  if(mode==='valid')assert.equal(messages.length,5);
  message={content:JSON.stringify({findings:[{title:'核实来源',field:'metrics',evidence:[{source_id:'doc:0',quote:'宏平均'},{source_id:'tool:metrics',quote:'4/5'}]}]})};
  if(mode==='loop')message.tool_calls=[call('read_calculation',{source_id:'tool:metrics'},'c6')];
 }
 return Response.json({choices:[{message}],usage:{prompt_tokens:12,completion_tokens:5}});
};
const rid=crypto.randomUUID();
const good=await (await send('alice',rid)).json();
assert.equal(good.findings[0].evidence.length,2);
assert.equal(good.trace.length,2);assert.equal(good.trace[0].tools.length,2);
assert.notEqual(good.trace[0].request_id,good.trace[1].request_id);
assert.equal((await send('alice',rid)).status,409);assert.equal(hits,2);
for(const bad of ['unknown','unauthorized','duplicate','loop']){
 mode=bad;const before=hits;const r=await send(bad);
 assert.equal(r.status,502);assert.equal((await r.json()).code,'invalid_tool');
 assert.equal(hits-before,bad==='loop'?2:1);
}
mode='empty';const empty=await (await send('empty')).json();
assert.equal(empty.findings[0].judgment,'insufficient');assert.deepEqual(empty.trace[0].tools[0].sources,[]);
env.DAILY_MAX='1';mode='valid';const before=hits;
const blocked=await send('capped');assert.equal(blocked.status,429);
assert.equal(hits,before+1);assert.equal((await blocked.json()).trace.length,1);
const records=db.prepare('SELECT * FROM lab_calls').all();
assert.equal(records.filter(c=>c.charged).length,hits);
assert(!JSON.stringify(records).includes('宏平均'));
console.log('OK bounded function calls, unauthorized sources, duplicate IDs, tool loop, empty results, quota for second call');
