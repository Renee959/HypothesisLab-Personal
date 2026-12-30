import assert from 'node:assert/strict';
import {arbitrate,summarize} from '../client/assets/arbitration.js';
import {issuesFor,reportText} from '../client/assets/browser-review.js?v=web3';
import {browserFetch,snapshot} from '../client/assets/browser-workspace.js?v=web3';
const ref={source_id:'plan:metrics',quote:'五次运行只报告最高宏平均 F1。',kind:'plan',name:'评价指标',locator:'方案字段'};
const make=(dimension,title,props={})=>({id:crypto.randomUUID(),dimension,title,field:'metrics',
 recommendation:'报告五次均值',judgment:'potential',severity:'high',rationale:'样本',verification:'核对汇总',evidence:[ref],...props});
const input=[
 make('method','仅报告五次运行最高宏平均 F1，存在选择性报告与结果高估风险'),
 make('data','仅报告五次运行的最高宏平均 F1，存在选择性报告与性能高估风险'),
 make('metrics','仅报告五次运行最高宏平均 F1，存在选择性报告且缺少不确定性'),
 make('repro','仅报告五次运行最高宏平均 F1 会引入测试集选择偏差'),
 make('repro','验证集选参缺少具体指标与候选范围',{field:'controls',evidence:[{source_id:'plan:controls',quote:'验证集选参'}]})
];
const initial=arbitrate(input);
assert.equal(initial.length,2);
assert.deepEqual(initial,arbitrate(input.toReversed()));
const merged=initial.find(x=>x.proposals.length===4);
assert.equal(merged.primary,'metrics');
assert.equal(merged.conflict,false);
assert.equal(summarize(input).raw,5);
assert.equal(arbitrate([...input,make('metrics','未报告置信区间')]).length,3);
assert.equal(arbitrate([...input,make('data','选择性报告',{evidence:[{...ref,quote:'仅保留最佳准确率'}]})]).length,3);
assert.equal(arbitrate([...input,make('data','选择性报告',{evidence:[]})]).length,3);
const disagree=make('method','不存在选择性报告',{severity:'low',recommendation:'不建议报告五次均值'});
const conflict=arbitrate([input[2],disagree])[0];
assert.ok(conflict.conflict&&conflict.reason.includes('结论方向不同')&&conflict.reason.includes('建议方向不同'));
assert.ok(arbitrate([input[2],{...disagree,title:input[2].title,severity:'high',judgment:'insufficient'}])[0].conflict);
const run={id:crypto.randomUUID(),model:'DeepSeek',created:'test',version:{content:{metrics:ref.quote},number:1},decisions:{},arbitration:1,
 steps:[input[2],disagree].map(x=>({dimension:x.dimension,findings:[x],status:'completed'}))};
assert.equal(issuesFor({...run,arbitration:undefined}).length,2);
snapshot().runs.push(run);
const decide=note=>browserFetch('/runs/'+run.id+'/issues/'+conflict.id+'/decision',{method:'PUT',headers:{'Content-Type':'application/json'},
 body:JSON.stringify({action:'edit',proposal_id:disagree.id,note,replacement:'展示全部结果'})});
assert.equal((await decide('')).status,422);
const response=await decide('核对五次运行的原始记录');
assert.equal(response.status,200);
const saved=await response.json();
assert.equal(saved.primary,'method');
assert.equal(saved.proposals.length,2);
const md=reportText(snapshot().runs[0],[],[]);
assert.ok(md.includes('人工已选择')&&md.includes('核对五次')&&md.includes(input[2].title)&&md.includes(disagree.title));
console.log('OK 5 to 2, independent claims, ordering, opposite verdicts, explicit human decision and report');

import {planReview,flowVersion} from '../client/assets/planner.js';
const version={id:'p',project_id:'lab',number:1,content:{metrics:'F1'}};
const prev={...run,version,version_id:'p',flowVersion,materials:[],
 steps:[...run.steps,{dimension:'data',findings:[],status:'completed'},{dimension:'repro',findings:[],status:'completed'}].map(x=>({...x,useTools:false}))};
const child={...version,parent_id:'p',id:'next',number:2};
const plan=planReview([prev],child,'DeepSeek',[]);
assert.deepEqual(plan.steps.filter(s=>!s.reused).map(s=>s.dimension),['method','metrics']);
console.log('OK conflicting views rechecked, unrelated views reusable');

import {recall} from '../client/assets/planner.js';
const rated=await browserFetch('/runs/'+run.id+'/issues/'+conflict.id+'/rating',{method:'PUT',
 headers:{'Content-Type':'application/json'},body:JSON.stringify({proposal_id:disagree.id,verdict:'contradicts'})});
assert.equal(rated.status,200);
assert.equal((await rated.json()).decision.action,'evidence');
assert.equal((await decide('重复采纳')).status,422);
const newer={...prev,...snapshot().runs[0],version,version_id:'p',flowVersion,materials:[]};
const next={...child,id:'third',parent_id:child.id};
const remember=(v,now=Date.now())=>recall([newer],v,'DeepSeek',[],[child],now);
assert.equal(remember(next)[0].retry,true);
assert.deepEqual(remember({...next,content:{metrics:'MAE'}}),[]);
assert.deepEqual(remember({...next,project_id:'other'}),[]);
assert.deepEqual(remember({...next,parent_id:'sibling'}),[]);
assert.deepEqual(remember(next,Date.now()+91*86400000),[]);
console.log('OK evidence downgrade, stale decision block, lineage and memory expiry');
